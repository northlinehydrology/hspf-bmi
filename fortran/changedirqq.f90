! HSPF's batch main program (HSPFBAT.FOR) calls Intel Fortran's CHANGEDIRQQ to a
! hard-coded Windows test folder. gfortran has no such routine; this one does
! nothing, so HSPF runs in the folder it was started in.
logical function changedirqq(dir)
  character(len=*), intent(in) :: dir
  changedirqq = .true.
end function changedirqq
