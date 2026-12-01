"""Disassemble specified, normally readable code ranges without changing process memory."""
import argparse
import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int)
    parser.add_argument('base', type=int)
    parser.add_argument('rvas', nargs='+', type=lambda x:int(x,0))
    parser.add_argument('--size', type=int, default=1024)
    args = parser.parse_args()
    if sys.platform!='win32':parser.error('This Windows/x64 memory tool cannot disassemble a live macOS Player; use inspect_roblox_avatar.py for static Mach-O inspection')
    import capstone
    kernel = ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.ReadProcessMemory.argtypes=[wintypes.HANDLE,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle = kernel.OpenProcess(0x410,False,args.pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    md=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_64)
    try:
        for rva in args.rvas:
            buffer=ctypes.create_string_buffer(args.size)
            count=ctypes.c_size_t()
            kernel.ReadProcessMemory(handle,args.base+rva,buffer,args.size,ctypes.byref(count))
            result='\n'.join(f'{i.address-0x140000000:#x} {i.mnemonic} {i.op_str}'
                             for i in md.disasm(buffer.raw[:count.value],0x140000000+rva))
            output=Path(f'diagnostics/reverse-engineering/code-{rva:x}.asm')
            output.write_text(result)
            print(f'RVA {rva:#x}, readable code bytes: {count.value}\n{result}\n')
    finally:
        kernel.CloseHandle(handle)
