! dssdump: regular time series from a HEC-DSS file, for comparing two runs' DSS files (HSPFBMI_DSS=1 builds).
!
!   dssdump <file.dss> <date> <time> <count> <pathname>...
!
! Reads <count> values of each pathname from <date> <time> (DSS's forms, such as 01JAN1976 2400) with the HEC-DSS
! library HSPF is linked with, and prints the pathname, heclib's status and the number of values read, then each
! value as its 32-bit word in hex and as a number. heclib stamps the time of every write into a DSS file, so two runs
! that write the same values give different bytes; their dumps are the same.
program dssdump
  implicit none
  integer, parameter :: maxvals = 1000000
  integer :: ifltab(1200), istat, nvals, n, i, k, iofset
  real, allocatable :: v(:)
  character(len=512) :: fname, path
  character(len=32) :: cdate, ctime, arg, cunits, ctype

  if (command_argument_count() < 5) then
    write (0, '(a)') 'usage: dssdump <file.dss> <date> <time> <count> <pathname>...'
    stop 2
  end if
  call get_command_argument(1, fname)
  call get_command_argument(2, cdate)
  call get_command_argument(3, ctime)
  call get_command_argument(4, arg)
  read (arg, *) nvals
  if (nvals < 1 .or. nvals > maxvals) stop 'dssdump: count out of range'
  allocate (v(nvals))
  call zset('MLEVEL', ' ', 0)
  call zopen(ifltab, trim(fname), istat)
  if (istat /= 0) then
    write (0, '(a,i0,2a)') 'dssdump: zopen status ', istat, ' for ', trim(fname)
    stop 1
  end if
  do k = 5, command_argument_count()
    call get_command_argument(k, path)
    n = nvals
    v = 0.0
    cunits = ' '
    ctype = ' '
    iofset = 0
    call zrrts(ifltab, trim(path), trim(cdate), trim(ctime), n, v, cunits, ctype, iofset, istat)
    write (*, '(a,1x,"status",1x,i0,1x,"values",1x,i0,1x,a,1x,a)') trim(path), istat, n, trim(cunits), trim(ctype)
    do i = 1, min(n, nvals)
      write (*, '(i0,1x,z8.8,1x,es16.8)') i, transfer(v(i), 0), v(i)
    end do
  end do
  call zclose(ifltab)
end program dssdump
