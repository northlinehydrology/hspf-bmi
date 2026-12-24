! hspf-bmi's HSPF batch program.
!
! The calls and their order are those of RESPEC's batch driver HSPFBAT.FOR
! (f90apps/Hspf12.5Intel/src), HSPF's own application-level main program,
! with three differences, none inside HSPF:
!   - the UCI file name is the first command-line argument (HSPFBAT reads it
!     from stdin on Unix, through XGTARG), so stdin is free for commands;
!   - no CHANGEDIRQQ to RESPEC's Windows test folder;
!   - with HSPFBMI_WINDOW_MINUTES set, after HSPF returns from a run it pauses
!     once more ("@hspfbmi done"), while every operation's OSV is still in
!     memory, so the last window's states can be read (hspf_bmi_hooks.f90).
program hspf_bmi_main
  use hspf_bmi_serve, only: window_minutes, serve, lastkeys
  implicit none
  integer, parameter :: messfl = 9          ! pmesfl.inc
  integer :: files(15), i, i0, usrfl, messu, retcod, rcl, sclu, sgrp, iopt
  real :: times, timee
  character(len=64) :: filnam, hmsnam
  character(len=12) :: acc, stat
  character(len=30) :: frmt
  external :: wdbfin, filopn, filblk, hspf, hdmesi, scclal, zipi, dssclo, uciinp, hdmesc, hdmest, wdbopn

  open (unit=99, file='error.fil')
  call wdbfin
  call cpu_time(times)
  call get_command_argument(1, filnam)
  if (len_trim(filnam) == 0) filnam = 'hspfuci.inp'      ! HSPFBAT's default

  i = 1
  hmsnam = 'hspfmsg.wdm'                                 ! fhsmes.inc
  call wdbopn(messfl, hmsnam, i, retcod)
  if (retcod /= 0) then
    write (*, *) 'Problem:', retcod, messfl, i, ' with ', hmsnam
    stop 2
  end if

  iopt = 1
  sclu = 201
  sgrp = 50
  call hdmesc(iopt, messfl, sclu, sgrp, filnam)
  usrfl = 7
  acc = 'SEQUENTIAL'
  frmt = 'FORMATTED'
  rcl = 0
  stat = 'OLD'
  call filopn(acc, frmt, rcl, stat, usrfl, filnam, retcod)
  if (retcod == 0) then
    i = 14
    i0 = 0
    call zipi(i, i0, files)
    files(15) = messfl
    call filblk(usrfl, files, retcod)
    rewind (usrfl)
    if (retcod == 0) then
      call scclal
      sgrp = 51
      iopt = 1
      call hdmest(iopt, messfl, sclu, sgrp)
      messu = files(1)
      call uciinp(usrfl, messfl, messu)
      write (messu, '(" FOUND RUN ")')
      write (messu, '(" FOUND END RUN ")')
      close (unit=usrfl)
      call hspf(files, retcod)
      if (retcod == 0 .and. window_minutes() > 0 .and. lastkeys(1) > 0) then
        call serve('done', lastkeys(1), lastkeys(2))
      end if
      call scclal
      iopt = 1
      if (retcod >= 0 .and. retcod <= 3) then
        sgrp = 52 + retcod
        call hdmest(iopt, messfl, sclu, sgrp)
      end if
    else
      sgrp = 56
      iopt = 1
      call hdmesi(iopt, messfl, sclu, sgrp, retcod)
    end if
  else
    sgrp = 57
    iopt = 1
    call hdmesi(iopt, messfl, sclu, sgrp, retcod)
  end if
  call dssclo
  call cpu_time(timee)
  write (99, '(3f10.3,1x,a)') timee - times, times, timee, trim(filnam)
  if (retcod /= 0) write (*, '(a,i6)') '@hspfbmi error hspf_retcod ', retcod
end program hspf_bmi_main
