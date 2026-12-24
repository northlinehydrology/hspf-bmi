! Lahey Fortran's TIME and DATE subroutines, for HEC-DSS builds (HSPFBMI_DSS=1, docs/hecdss.md).
!
! The HEC-DSS library in RESPEC's source (lib3.0/SRC/hec) stamps each DSS file and record with the date and time of
! the write. It gets them from Lahey's runtime: CALL TIME(C) gives 'hh:mm:ss.cc' and CALL DATE(C) gives 'mm/dd/yy'.
! gfortran's runtime has neither, so these give the same strings from DATE_AND_TIME.
subroutine time(ct)
  character(len=*), intent(out) :: ct
  integer :: v(8)
  call date_and_time(values=v)
  write (ct, '(i2.2,":",i2.2,":",i2.2,".",i2.2)') v(5), v(6), v(7), v(8) / 10
end subroutine time

subroutine date(ct)
  character(len=*), intent(out) :: ct
  integer :: v(8)
  call date_and_time(values=v)
  write (ct, '(i2.2,"/",i2.2,"/",i2.2)') v(2), v(3), mod(v(1), 100)
end subroutine date
