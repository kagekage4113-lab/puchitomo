"""Physical monitor/window geometry for the application's own HWND on Windows."""
import ctypes
import sys
from ctypes import wintypes

AVAILABLE=sys.platform=='win32'

if AVAILABLE:
    user32=ctypes.WinDLL('user32',use_last_error=True)
    class MONITORINFO(ctypes.Structure):
        _fields_=[('cbSize',wintypes.DWORD),('rcMonitor',wintypes.RECT),('rcWork',wintypes.RECT),('dwFlags',wintypes.DWORD)]
    user32.GetWindowRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype=wintypes.BOOL
    user32.GetCursorPos.argtypes=[ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype=wintypes.BOOL
    user32.MonitorFromPoint.argtypes=[wintypes.POINT,wintypes.DWORD]
    user32.MonitorFromPoint.restype=wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes=[wintypes.HWND,wintypes.DWORD]
    user32.MonitorFromWindow.restype=wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes=[wintypes.HMONITOR,ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype=wintypes.BOOL
    user32.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
    user32.SetWindowPos.restype=wintypes.BOOL
    MONITORENUMPROC=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HMONITOR,wintypes.HDC,ctypes.POINTER(wintypes.RECT),wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes=[wintypes.HDC,ctypes.POINTER(wintypes.RECT),MONITORENUMPROC,wintypes.LPARAM]
    user32.EnumDisplayMonitors.restype=wintypes.BOOL

def window_rect(hwnd):
    if not AVAILABLE:return None
    r=wintypes.RECT()
    if user32.GetWindowRect(hwnd,ctypes.byref(r)):return (r.left,r.top,r.right,r.bottom)

def cursor_monitor(primary=False):
    if not AVAILABLE:return None
    if primary:return user32.MonitorFromPoint(wintypes.POINT(0,0),1)
    p=wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(p)):return user32.MonitorFromPoint(p,2)

def cursor_position():
    if not AVAILABLE:return None
    p=wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(p)):return p.x,p.y

def move_window(hwnd,x,y):
    if not AVAILABLE:return False
    return bool(user32.SetWindowPos(hwnd,None,int(x),int(y),0,0,0x0001|0x0004|0x0010))

def window_monitor(hwnd):
    if AVAILABLE:return user32.MonitorFromWindow(hwnd,0)

def work_area(monitor):
    if not AVAILABLE or not monitor:return None
    info=MONITORINFO(); info.cbSize=ctypes.sizeof(info)
    if user32.GetMonitorInfoW(monitor,ctypes.byref(info)):
        r=info.rcWork; return (r.left,r.top,r.right,r.bottom)

def monitor_rects():
    """Physical monitor bounds (including taskbars), keyed by HMONITOR."""
    if not AVAILABLE:return {}
    monitors={}
    @MONITORENUMPROC
    def collect(monitor,dc,rect,data):
        r=rect.contents; monitors[monitor]=(r.left,r.top,r.right,r.bottom)
        return True
    user32.EnumDisplayMonitors(None,None,collect,0)
    return monitors

def overlap_area(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))

def choose_monitor(rect,monitors,original=None):
    if not monitors:return None
    scores={monitor:overlap_area(rect,bounds) for monitor,bounds in monitors.items()}
    best=max(scores.values())
    if original in scores and scores[original]==best:return original
    if best==0:return None
    return next(monitor for monitor,score in scores.items() if score==best)

def clamp_position(rect,area):
    """Keep the dropped position whenever possible; move only as far as necessary."""
    x,y,r,b=rect; l,t,ar,ab=area
    return max(l,min(x,ar-(r-x))),max(t,min(y,ab-(b-y)))

def contain_window(hwnd,monitor):
    area=work_area(monitor); rect=window_rect(hwnd)
    if not area or not rect:return False
    # Qt may round a physical pixel on a mixed-DPI boundary after SetWindowPos.
    # A tiny inset keeps the whole window on the chosen side.
    l,t,r,b=area
    safe=(l+2,t+2,r-2,b-2) if rect[2]-rect[0]<=r-l-4 and rect[3]-rect[1]<=b-t-4 else area
    x,y=clamp_position(rect,safe)
    return (x,y)==rect[:2] or move_window(hwnd,x,y)

def intersects_monitor(rect):
    """MonitorFromRect returns NULL for a rect with no physical screen overlap."""
    if not AVAILABLE:return None
    user32.MonitorFromRect.argtypes=[ctypes.POINTER(wintypes.RECT),wintypes.DWORD]
    user32.MonitorFromRect.restype=wintypes.HMONITOR
    r=wintypes.RECT(*rect)
    return bool(user32.MonitorFromRect(ctypes.byref(r),0))

def move_to_corner(hwnd,monitor):
    area=work_area(monitor); rect=window_rect(hwnd)
    if not area or not rect:return False
    l,t,r,b=area; x,y,rx,by=rect
    return move_window(hwnd,max(l,r-(rx-x)-30),max(t,b-(by-y)-35))
