from pathlib import Path
import pefile
from capstone import *
p=Path(r"I:\nmstool\Coordinates tool\Stellarry_GNAT星球勘测器\.analysis\NMS_179292_6213BED7.exe")
pe=pefile.PE(str(p),fast_load=True); base=int(pe.OPTIONAL_HEADER.ImageBase)
md=Cs(CS_ARCH_X86,CS_MODE_64)
for rva,size in [(0x14f37d0,0x207)]:
 off=pe.get_offset_from_rva(rva); data=pe.__data__[off:off+size]
 print(f"--- RVA {rva:x}")
 for i in md.disasm(data,base+rva):
  print(f"{i.address:016X} {i.mnemonic:8} {i.op_str}")
  if i.mnemonic=='ret': break

