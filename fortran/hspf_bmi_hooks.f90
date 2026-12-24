! hspf-bmi: the driver routines HSPF leaves to the program that runs it.
!
! HSPF's library (RESPEC lib3.0, HSPF 12.5) calls two routines that each HSPF
! application supplies itself. The batch driver (Hspsta.for) ships them as
! dummies; WinHSPF's driver uses them for IHM, the HSPF-MODFLOW coupling:
!
!   HSPF_INI   - once per INGROUP, from OSUP: return EXUPFG = 1 and EXTWID,
!                the number of intervals between external updates. HSPF then
!                ends an INSPAN at every EXTWID intervals.
!   EXT_UPDATE - from OSUPER at the start of each INSPAN, before any time
!                series are read or any operation runs. Every operation's
!                state (its OSV) is in memory (COMMON /COSVM/) at this point.
!
! These versions pause the run at each window boundary and talk to the caller
! over stdin and stdout, one line each way, every line out prefixed
! "@hspfbmi ". hspf_bmi_main.f90 pauses once more after the run, so the last
! window's states can be read too. The window is HSPFBMI_WINDOW_MINUTES;
! unset or 0, the routines behave exactly like the stock dummies (no pauses,
! HSPF's own INSPAN width).
!
! Out:  @hspfbmi ingroup <delt> <opst> <opnd> <extwid>     (one per INGROUP)
!       @hspfbmi pause <yr> <mo> <dy> <hr> <mi> <fopkey> <lopkey>
!       @hspfbmi done <yr> <mo> <dy> <hr> <mi> <fopkey> <lopkey>   (after the run)
!                (the date of the last interval done, from the first
!                 operation's OSV, as HSPF keeps it: hour HR ends at MI = 60)
! In, while paused:
!   go                     run to the next window boundary (after "done": exit)
!   ops                    each operation in the ingroup: omcode optno osvkst osvknd tsgkst tsgknd
!   geti <rec> <off>       the INTEGER at OSVM(off, rec)
!   getz <rec> <off>       the word at OSVM(off, rec), as 8 hex digits
!   setz <rec> <off> <hex> set the word at OSVM(off, rec) from 8 hex digits
!   dump <path>            every operation's OSV words, as a stream file
!   want <path>            the OSV words gather writes: (rec, off) pairs of 32-bit integers in a stream file
!   gather <path>          the words want named, now, in its order, as a stream file
!   tsi <key>              time series instruction <key> (TSGPM(:, key)): its 220 words, as 8 hex digits each
!   tsetz <key> <w> <hex>  set word <w> of time series instruction <key> from 8 hex digits
!   wdmstart <key>         for an instruction that reads a WDM file: WDATIM's return code and the start of its
!                          dataset's data (6 integers). WDATIM reads the dataset's label, not its values, so it leaves
!                          the state WDTGET keeps between reads alone
!   replay <n> <path>      run on to pause <n> without announcing the pauses before it, writing words at the pauses
!                          they were written at: <path> holds records of five 32-bit integers (pause, kind, a, b,
!                          word), in order of pause, kind 1 for OSVM(b, a) and kind 2 for word b of time series
!                          instruction a. Pauses count from 0, the run's first. Records for this pause are written
!                          at once; the next go runs to pause <n>, which is announced as usual
!
! A REAL travels as its bit pattern (getz/setz), so a value read and set back
! is the same to the bit. TSGET copies each instruction from TSGPM at every
! inspan (GETTSI), so an instruction set at a pause is the one HSPF reads the
! next window's input with; HSPF's own special actions change an input's MFACT
! the same way (UPDMFT, Specact.FOR).
module hspf_bmi_serve
  implicit none
  private
  public :: window_minutes, serve, lastkeys, wdmunits

  ! HSPF's in-memory OSV and OSUP files (posvm.inc/cosvm.inc, cosupm.inc)
  integer, parameter :: posvsz = 30000, maxosp = 1021
  integer :: osvm(500, posvsz)
  common /cosvm/ osvm
  integer :: osupm(11, maxosp)
  common /cosupm/ osupm
  ! HSPF's in-memory time series instructions (ctsgpm.inc): 220 words each, laid out as COMMON /SCRTCH/ (ctsin.inc)
  integer, parameter :: maxtsf = 250000, tslen = 220
  integer :: tsgpm(tslen, maxtsf)
  common /ctsgpm/ tsgpm

  include 'hspf_bmi_dates.inc'

  ! keys of the ingroup paused last
  integer, save :: lastkeys(2) = 0
  ! the WDM files' units (FILES(11:14)), from EXT_UPDATE
  integer, save :: wdmunits(4) = 0
  ! the OSV words gather writes, as (rec, off) pairs, from want
  integer, allocatable, save :: wanted(:, :)
  ! pauses so far, the run's first being 0
  integer, save :: npause = -1
  ! a replay: its records (pause, kind, a, b, word), the next one to write, and the pause it runs on to (-1: none)
  integer, allocatable, save :: replayed(:, :)
  integer, save :: nextrec = 1, replayto = -1

contains

  integer function window_minutes()
    character(len=32) :: env
    integer :: stat
    window_minutes = 0
    call get_environment_variable('HSPFBMI_WINDOW_MINUTES', env, status=stat)
    if (stat == 0) read (env, *, iostat=stat) window_minutes
    if (stat /= 0 .or. window_minutes < 0) window_minutes = 0
  end function window_minutes

  logical function inside(r, o)
    integer, intent(in) :: r, o
    inside = r >= 1 .and. r <= posvsz .and. o >= 1 .and. o <= 500
  end function inside

  logical function inside_ts(key, w)
    integer, intent(in) :: key, w
    inside_ts = key >= 1 .and. key <= maxtsf .and. w >= 1 .and. w <= tslen
  end function inside_ts

  ! write the replay's records for this pause
  subroutine replay_words()
    do while (nextrec <= size(replayed, 2))
      if (replayed(1, nextrec) /= npause) exit
      if (replayed(2, nextrec) == 1) then
        osvm(replayed(4, nextrec), replayed(3, nextrec)) = replayed(5, nextrec)
      else
        tsgpm(replayed(4, nextrec), replayed(3, nextrec)) = replayed(5, nextrec)
      end if
      nextrec = nextrec + 1
    end do
  end subroutine replay_words

  ! read a replay's records from path, checking each one's pause (from this one to target, in order) and address
  logical function read_replay(path, target)
    character(len=*), intent(in) :: path
    integer, intent(in) :: target
    integer :: u, ios, n, j
    integer(8) :: bytes
    read_replay = .false.
    if (allocated(replayed)) deallocate (replayed)
    open (newunit=u, file=trim(path), access='stream', form='unformatted', status='old', iostat=ios)
    if (ios /= 0) return
    inquire (unit=u, size=bytes)
    n = int(bytes / 20)
    allocate (replayed(5, n))
    if (n > 0) read (u, iostat=ios) replayed
    close (u)
    if (ios /= 0 .or. bytes /= 20_8 * n .or. target < npause) return
    do j = 1, n
      if (replayed(1, j) < npause .or. replayed(1, j) > target) return
      if (j > 1) then
        if (replayed(1, j) < replayed(1, j - 1)) return
      end if
      select case (replayed(2, j))
      case (1)
        if (.not. inside(replayed(3, j), replayed(4, j))) return
      case (2)
        if (.not. inside_ts(replayed(3, j), replayed(4, j))) return
      case default
        return
      end select
    end do
    nextrec = 1
    read_replay = .true.
  end function read_replay

  ! announce a pause ("pause" or "done") and answer commands until "go"
  subroutine serve(what, fopkey, lopkey)
    character(len=*), intent(in) :: what
    integer, intent(in) :: fopkey, lopkey
    character(len=512) :: line, path
    character(len=8) :: cmd
    integer :: rec, off, ios, k, ival, d(5), u, j, w, retcod, strt(6), stop(6), tstep, tcode, n
    integer(8) :: bytes

    lastkeys = [fopkey, lopkey]
    npause = npause + 1
    if (replayto >= 0) then
      ! a replay: this pause's words, then on unannounced until its last pause (or the run's end)
      call replay_words()
      if (npause < replayto .and. what == 'pause') return
      replayto = -1
      deallocate (replayed)
    end if
    ! the date the ingroup's first operation keeps in its OSV; date_word, from tools/osvmap.py, gives where each
    ! operation type keeps YR, MON, DAY, HR and MIN
    ! (word w of an operation's OSV is word mod(w-1, 500)+1 of its record (w-1)/500 after the first)
    d = -1
    k = osupm(1, fopkey)
    if (k >= 1 .and. k <= size(date_word)) then
      do j = 1, 5
        w = date_word(k) + j - 1
        d(j) = osvm(mod(w - 1, 500) + 1, osupm(7, fopkey) + (w - 1) / 500)
      end do
    end if
    write (*, '(a,a,1x,5i6,2i8)') '@hspfbmi ', what, d, fopkey, lopkey
    flush (6)

    do
      read (*, '(a)', iostat=ios) line
      if (ios /= 0) return            ! the caller has gone: run to the end
      read (line, *, iostat=ios) cmd
      if (ios /= 0) cycle
      select case (trim(cmd))
      case ('go')
        return
      case ('ops')
        do k = fopkey, lopkey
          write (*, '(a,6i8)') '@hspfbmi op ', osupm(1, k), osupm(2, k), osupm(7, k), osupm(8, k), &
                               osupm(3, k), osupm(4, k)
        end do
        write (*, '(a)') '@hspfbmi end'
      case ('geti')
        read (line, *, iostat=ios) cmd, rec, off
        if (ios == 0 .and. inside(rec, off)) then
          write (*, '(a,i12)') '@hspfbmi val ', osvm(off, rec)
        else
          write (*, '(a)') '@hspfbmi error bad_address'
        end if
      case ('getz')
        read (line, *, iostat=ios) cmd, rec, off
        if (ios == 0 .and. inside(rec, off)) then
          write (*, '(a,z8.8)') '@hspfbmi val ', osvm(off, rec)
        else
          write (*, '(a)') '@hspfbmi error bad_address'
        end if
      case ('setz')
        read (line, *, iostat=ios) cmd, rec, off
        if (ios == 0 .and. inside(rec, off)) then
          path = adjustr(line)
          k = len(path)
          read (path(k - 7:k), '(z8)', iostat=ios) ival
        else
          ios = 1
        end if
        if (ios == 0) then
          osvm(off, rec) = ival
          write (*, '(a)') '@hspfbmi ok'
        else
          write (*, '(a)') '@hspfbmi error bad_setz'
        end if
      case ('tsi')
        read (line, *, iostat=ios) cmd, rec
        if (ios == 0 .and. inside_ts(rec, 1)) then
          write (*, '(a,220(1x,z8.8))') '@hspfbmi val', tsgpm(:, rec)
        else
          write (*, '(a)') '@hspfbmi error bad_address'
        end if
      case ('tsetz')
        read (line, *, iostat=ios) cmd, rec, off
        if (ios == 0 .and. inside_ts(rec, off)) then
          path = adjustr(line)
          k = len(path)
          read (path(k - 7:k), '(z8)', iostat=ios) ival
        else
          ios = 1
        end if
        if (ios == 0) then
          tsgpm(off, rec) = ival
          write (*, '(a)') '@hspfbmi ok'
        else
          write (*, '(a)') '@hspfbmi error bad_tsetz'
        end if
      case ('wdmstart')
        ! the WDM file from VOLCOD (-1 to -4) and the dataset FILE (words 3 and 4 of COMMON /SCRTCH/)
        read (line, *, iostat=ios) cmd, rec
        if (ios == 0 .and. inside_ts(rec, 1)) then
          if (tsgpm(3, rec) < 0 .and. tsgpm(3, rec) >= -4) then
            call wdatim(wdmunits(-tsgpm(3, rec)), tsgpm(4, rec), strt, stop, tstep, tcode, retcod)
            write (*, '(a,7i8)') '@hspfbmi val ', retcod, strt
          else
            write (*, '(a)') '@hspfbmi error not_a_wdm_read'
          end if
        else
          write (*, '(a)') '@hspfbmi error bad_address'
        end if
      case ('dump')
        ! list-directed input stops at '/', so the path is the rest of the line
        path = adjustl(line(index(line, 'dump') + 4:))
        open (newunit=u, file=trim(path), access='stream', form='unformatted', &
              status='replace', iostat=ios)
        if (ios == 0) then
          do k = fopkey, lopkey
            write (u) osupm(1, k), osupm(2, k), osupm(7, k), osupm(8, k)
            write (u) osvm(:, osupm(7, k):osupm(8, k))
          end do
          close (u)
          write (*, '(a)') '@hspfbmi ok'
        else
          write (*, '(a)') '@hspfbmi error dump_open'
        end if
      case ('want')
        path = adjustl(line(index(line, 'want') + 4:))
        if (allocated(wanted)) deallocate (wanted)
        open (newunit=u, file=trim(path), access='stream', form='unformatted', status='old', iostat=ios)
        if (ios == 0) then
          inquire (unit=u, size=bytes)
          n = int(bytes / 8)
          allocate (wanted(2, n))
          if (n > 0) read (u, iostat=ios) wanted
          close (u)
          if (ios == 0) then
            if (any(wanted(1, :) < 1 .or. wanted(1, :) > posvsz .or. wanted(2, :) < 1 .or. wanted(2, :) > 500)) ios = 1
          end if
          if (ios /= 0) deallocate (wanted)
        end if
        if (ios == 0) then
          write (*, '(a)') '@hspfbmi ok'
        else
          write (*, '(a)') '@hspfbmi error bad_want'
        end if
      case ('gather')
        path = adjustl(line(index(line, 'gather') + 6:))
        ios = 1
        if (allocated(wanted)) open (newunit=u, file=trim(path), access='stream', form='unformatted', &
                                     status='replace', iostat=ios)
        if (ios == 0) then
          write (u) (osvm(wanted(2, j), wanted(1, j)), j = 1, size(wanted, 2))
          close (u)
          write (*, '(a)') '@hspfbmi ok'
        else
          write (*, '(a)') '@hspfbmi error gather'
        end if
      case ('replay')
        ! the pause to run on to, then the path, the rest of the line
        path = adjustl(line(index(line, 'replay') + 6:))
        k = index(path, ' ')
        read (path(:k), *, iostat=ios) n
        if (ios == 0) then
          path = adjustl(path(k:))
          if (.not. read_replay(path, n)) ios = 1
        end if
        if (ios == 0) then
          call replay_words()
          if (n > npause) then
            replayto = n
          else
            deallocate (replayed)
          end if
          write (*, '(a)') '@hspfbmi ok'
        else
          if (allocated(replayed)) deallocate (replayed)
          write (*, '(a)') '@hspfbmi error bad_replay'
        end if
      case default
        write (*, '(a,a)') '@hspfbmi error unknown_command ', trim(cmd)
      end select
      flush (6)
    end do
  end subroutine serve

end module hspf_bmi_serve

subroutine hspf_ini(delt, opst, opnd, opntab, exupfg, extwid)
  use hspf_bmi_serve, only: window_minutes
  implicit none
  integer, intent(in) :: delt, opst, opnd
  integer, intent(in) :: opntab(20, opnd)
  integer, intent(out) :: exupfg, extwid
  integer :: wmin

  exupfg = 0
  extwid = 0
  wmin = window_minutes()
  if (wmin == 0) return
  if (mod(wmin, delt) /= 0) then
    write (*, '(a,2i8)') '@hspfbmi error window_not_multiple_of_delt ', wmin, delt
    flush (6)
    stop 3
  end if
  exupfg = 1
  extwid = wmin / delt
  write (*, '(a,4i8)') '@hspfbmi ingroup ', delt, opst, opnd, extwid
  flush (6)
end subroutine hspf_ini

subroutine ext_update(wdmsfl, fopkey, lopkey, osupm)
  use hspf_bmi_serve, only: serve, wdmunits
  implicit none
  integer, intent(in) :: wdmsfl(5), fopkey, lopkey
  integer, intent(in) :: osupm(11, lopkey)
  wdmunits = wdmsfl(1:4)
  call serve('pause', fopkey, lopkey)
end subroutine ext_update
