! hspf-bmi: write time series into a WDM file with RESPEC's own WDM library, the one HSPF reads WDM files with.
!
!   hspf-bmi-wdm <job>
!
! The job file, which hspf_bmi.wdm writes, holds (one item a line unless stated):
!   the WDM file's path                 (the file is made if it doesn't exist)
!   HSPF's message file's path          (hspfmsg.wdm: the library checks each attribute against it)
!   the number of datasets
! and for each dataset:
!   dsn tcode tsstep tsbyr tsform year month day hour minute nval
!   its TSTYPE                          (up to 4 characters)
!   nval values, each a REAL's bit pattern as 8 hex digits, 8 a line
!
! Each dataset is made as HSPF makes a missing output dataset (HRINWDM.FOR): WDBCRL adds a time series label
! of the library's default size, and WDBSAI and WDBSAC set its time units TCODE (17), time step TSSTEP (33), group
! TGROUP (34, years), first year TSBYR (27), form TSFORM (84) and type TSTYPE (1) and IDCONS (289). WDTPUT then
! writes the values from the date given, the start of the first value's interval. A value travels as its bit pattern,
! so the file holds the REAL given, to the bit. A dataset that already exists is refused.
!
! Out, one line each: "@hspfbmi ok <dsn>" for each dataset written, or "@hspfbmi error <what> <dsn> <code>" with the
! library's return code, and stop 2.
program hspf_bmi_wdm
  implicit none
  integer, parameter :: wdm = 41, msg = 40
  character(len=4096) :: job, wdmpath, msgpath
  character(len=4) :: tstype
  character(len=1) :: c4(4), c8(8)
  integer :: u, ios, n, k, i, ret, dsn, tcode, tsstep, tsbyr, tsform, nval, dates(6), lrec
  integer :: iv(1)
  logical :: there
  real, allocatable :: values(:)
  integer, allocatable :: bits(:)

  call get_command_argument(1, job)
  open (newunit=u, file=trim(job), status='old', action='read', iostat=ios)
  if (ios /= 0) call fail('job', 0, ios)
  read (u, '(a)') wdmpath
  read (u, '(a)') msgpath
  read (u, *) n

  call wdbopn(msg, trim(msgpath), 1, ret)
  if (ret /= 0) call fail('message_file', 0, ret)
  inquire (file=trim(wdmpath), exist=there)
  if (there) then
    call wdbopn(wdm, trim(wdmpath), 0, ret)
  else
    call wdbopn(wdm, trim(wdmpath), 2, ret)
  end if
  if (ret /= 0) call fail('wdm_file', 0, ret)

  do k = 1, n
    read (u, *) dsn, tcode, tsstep, tsbyr, tsform, dates(1:5), nval
    dates(6) = 0
    read (u, '(a)') tstype
    allocate (bits(nval), values(nval))
    read (u, '(8(z8,1x))') bits
    values = transfer(bits, values)

    call wddsck(wdm, dsn, lrec, ret)
    if (ret /= -81) call fail('dataset_exists', dsn, ret)
    call wdbcrl(wdm, dsn, 1, ret)
    if (ret /= 0) call fail('label', dsn, ret)
    iv = tcode
    call wdbsai(wdm, dsn, msg, 17, 1, iv, ret)
    if (ret /= 0) call fail('tcode', dsn, ret)
    iv = tsstep
    call wdbsai(wdm, dsn, msg, 33, 1, iv, ret)
    if (ret /= 0) call fail('tsstep', dsn, ret)
    iv = 6
    call wdbsai(wdm, dsn, msg, 34, 1, iv, ret)
    if (ret /= 0) call fail('tgroup', dsn, ret)
    iv = tsbyr
    call wdbsai(wdm, dsn, msg, 27, 1, iv, ret)
    if (ret /= 0) call fail('tsbyr', dsn, ret)
    iv = tsform
    call wdbsai(wdm, dsn, msg, 84, 1, iv, ret)
    if (ret /= 0) call fail('tsform', dsn, ret)
    do i = 1, 4
      c4(i) = tstype(i:i)
    end do
    call wdbsac(wdm, dsn, msg, 1, 4, c4, ret)
    if (ret /= 0) call fail('tstype', dsn, ret)
    c8 = ' '
    c8(1:4) = c4
    call wdbsac(wdm, dsn, msg, 289, 8, c8, ret)
    if (ret /= 0) call fail('idcons', dsn, ret)

    call wdtput(wdm, dsn, tsstep, dates, nval, 0, 0, tcode, values, ret)
    if (ret /= 0) call fail('wdtput', dsn, ret)
    write (*, '(a,i0)') '@hspfbmi ok ', dsn
    deallocate (bits, values)
  end do
  close (u)

  call wdflcl(wdm, ret)
  if (ret /= 0) call fail('close', 0, ret)
  close (wdm)

contains

  subroutine fail(what, dsn, code)
    character(len=*), intent(in) :: what
    integer, intent(in) :: dsn, code
    write (*, '(a,a,1x,i0,1x,i0)') '@hspfbmi error ', what, dsn, code
    flush (6)
    stop 2
  end subroutine fail

end program hspf_bmi_wdm
