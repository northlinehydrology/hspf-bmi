C     COMMON /CRINTP/ at its full size, as a definition.
C
C     HSPF's run interpreter keeps its tables in COMMON /CRINTP/, and RESPEC's
C     include files declare that block at three sizes: 128000 bytes (CRIN1.INC,
C     CRIN2.INC), 129600 bytes (CSPEC.INC) and 1388000 bytes (CRIN3.INC and
C     CRIN4.INC, the time series linkage interpreter's view). Linkers that
C     follow the usual rule give a common block the largest size any object
C     declares. Apple's linker since Xcode 15 does not: it compares the sizes
C     in their low 16 bits only, so on macOS /CRINTP/ was given 129600 bytes,
C     and HSPF's time series linkage interpreter wrote past its end into the
C     special actions' tables that follow it (docs/feasibility.md).
C
C     This block data unit defines /CRINTP/ through CRIN3.INC, RESPEC's own
C     declaration of its largest view, so every linker gives it that size.
C     Nothing in HSPF changes: the other views share the block as before.
C
      BLOCK DATA HBMCRI
      INCLUDE 'CRIN3.INC'
      DATA FILE(1) /0/
      END
