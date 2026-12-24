! hspf-bmi: the two driver routines HSPF leaves to the program that runs it.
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
! "@hspfbmi ". The window is HSPFBMI_WINDOW_MINUTES; unset or 0, they behave
! exactly like the stock dummies (no pauses, HSPF's own INSPAN width).
!
! Out:  @hspfbmi ingroup <delt> <opst> <opnd> <extwid>
!       @hspfbmi pause <yr> <mo> <dy> <hr> <mi> <fopkey> <lopkey>
!                (the date of the last interval done, from the first
!                 operation's OSV, in HSPF's form: 24:00 ends a day)
! In, while paused:
!   go                     run to the next window boundary
!   ops                    each operation in the ingroup: omcode optno osvkst osvknd
!   geti <rec> <off>       the INTEGER at OSVM(off, rec)
!   getz <rec> <off>       the word at OSVM(off, rec), as 8 hex digits
!   setz <rec> <off> <hex> set the word at OSVM(off, rec) from 8 hex digits
!   dump <path>            every operation's OSV words, as a stream file
!
! A REAL travels as its bit pattern (getz/setz), so a value read and set back
! is the same to the bit.
subroutine hspf_ini(delt, opst, opnd, opntab, exupfg, extwid)
  implicit none
  integer, intent(in) :: delt, opst, opnd
  integer, intent(in) :: opntab(20, opnd)
  integer, intent(out) :: exupfg, extwid
  character(len=32) :: env
  integer :: stat, wmin

  exupfg = 0
  extwid = 0
  wmin = 0
  call get_environment_variable('HSPFBMI_WINDOW_MINUTES', env, status=stat)
  if (stat == 0) read (env, *, iostat=stat) wmin
  if (stat /= 0) wmin = 0
  if (wmin <= 0) return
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
  implicit none
  integer, intent(in) :: wdmsfl(5), fopkey, lopkey
  integer, intent(in) :: osupm(11, lopkey)
  ! HSPF's in-memory OSV file (posvm.inc, cosvm.inc)
  integer, parameter :: posvsz = 30000
  integer :: osvm(500, posvsz)
  common /cosvm/ osvm
  character(len=512) :: line, path
  character(len=8) :: cmd
  integer :: rec, off, ios, k, ival, d(5), base, u

  ! PERLND and IMPLND keep YR..MIN at OSV words 84-88, RCHRES at 83-87
  base = 84
  if (osupm(1, fopkey) == 3) base = 83
  do k = 1, 5
    d(k) = osvm(base + k - 1, osupm(7, fopkey))
  end do
  write (*, '(a,5i6,2i8)') '@hspfbmi pause ', d, fopkey, lopkey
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
        write (*, '(a,4i8)') '@hspfbmi op ', osupm(1, k), osupm(2, k), osupm(7, k), osupm(8, k)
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
      if (ios == 0) read (line, '(a)') path
      if (ios == 0 .and. inside(rec, off)) then
        k = len_trim(path)
        read (path(k - 7:k), '(z8)', iostat=ios) ival
      end if
      if (ios == 0 .and. inside(rec, off)) then
        osvm(off, rec) = ival
        write (*, '(a)') '@hspfbmi ok'
      else
        write (*, '(a)') '@hspfbmi error bad_setz'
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
    case default
      write (*, '(a,a)') '@hspfbmi error unknown_command ', trim(cmd)
    end select
    flush (6)
  end do

contains

  logical function inside(r, o)
    integer, intent(in) :: r, o
    inside = r >= 1 .and. r <= posvsz .and. o >= 1 .and. o <= 500
  end function inside

end subroutine ext_update
