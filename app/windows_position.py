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
    gdi32=ctypes.WinDLL('gdi32',use_last_error=True)
    gdi32.CreateCompatibleDC.argtypes=[wintypes.HDC]
    gdi32.CreateCompatibleDC.restype=wintypes.HDC
    gdi32.SelectObject.argtypes=[wintypes.HDC,wintypes.HGDIOBJ]
    gdi32.SelectObject.restype=wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes=[wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes=[wintypes.HDC]
    class BlendFunction(ctypes.Structure):
        _fields_=[('operation',ctypes.c_ubyte),('flags',ctypes.c_ubyte),
                  ('opacity',ctypes.c_ubyte),('alpha_format',ctypes.c_ubyte)]
    user32.UpdateLayeredWindow.argtypes=[
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF,
        ctypes.POINTER(BlendFunction), wintypes.DWORD]
    user32.UpdateLayeredWindow.restype=wintypes.BOOL
    user32.SendMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user32.SendMessageW.restype=ctypes.c_ssize_t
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

def present_drag_frame(hwnd, x, y, image):
    """Move this layered window and replace its old pixels in the same desktop update."""
    if not AVAILABLE or not hasattr(image, 'toHBITMAP'):
        return False
    rect = window_rect(hwnd)
    if not rect or (image.width(), image.height()) != (rect[2]-rect[0], rect[3]-rect[1]):
        # A DPI change can leave the Qt buffer and native window one pixel apart.
        # Never resize the window to match an intermediate frame.
        return False
    dc = gdi32.CreateCompatibleDC(None)
    if not dc:
        return False
    bitmap = old = None
    try:
        bitmap = image.toHBITMAP()
        if not bitmap:
            return False
        old = gdi32.SelectObject(dc, bitmap)
        if not old:
            return False
        dst = wintypes.POINT(x, y)
        src = wintypes.POINT(0, 0)
        size = wintypes.SIZE(image.width(), image.height())
        blend = BlendFunction(0, 0, 255, 1)  # AC_SRC_OVER with per-pixel alpha
        if not user32.UpdateLayeredWindow(hwnd, None, ctypes.byref(dst), ctypes.byref(size),
                                         dc, ctypes.byref(src), 0, ctypes.byref(blend), 2):
            return False
        # UpdateLayeredWindow can move the HWND without notifying Qt. Otherwise
        # the next Qt paint can put the window back at the pre-grab coordinates.
        if rect[:2] != (x, y):
            user32.SendMessageW(hwnd, 0x0003, 0, (x & 0xffff) | ((y & 0xffff) << 16))  # WM_MOVE
        return True
    finally:
        if old:
            gdi32.SelectObject(dc, old)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(dc)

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
    if best==0:return None
    if original in scores and scores[original]==best:return original
    return next(monitor for monitor,score in scores.items() if score==best)

def clamp_position(rect,area):
    """Keep the dropped position whenever possible; move only as far as necessary."""
    x,y,r,b=rect; l,t,ar,ab=area
    return max(l,min(x,ar-(r-x))),max(t,min(y,ab-(b-y)))

def content_rect(rect, padding=0):
    """Physical rectangle of the pet and controls, excluding the transparent swing gutter."""
    if not rect:
        return None
    x,y,r,b=rect
    return x+padding,y+padding,r-padding,b-padding

def bounded_origin(rect,area,padding=0,work_areas=()):
    """Physical HWND origin. While dragging, allow a fully covered shared seam."""
    content=content_rect(rect,padding)
    if work_areas and sum(overlap_area(content,a) for a in work_areas)==overlap_area(content,content):
        return rect[:2]
    # Qt may round a physical pixel on a mixed-DPI boundary after SetWindowPos.
    # A tiny inset keeps the whole window on the chosen side.
    l,t,r,b=area
    safe=(l+2,t+2,r-2,b-2) if content[2]-content[0]<=r-l-4 and content[3]-content[1]<=b-t-4 else area
    x,y=clamp_position(content,safe)
    return x-padding,y-padding

def contain_window(hwnd,monitor,padding=0):
    area=work_area(monitor); rect=window_rect(hwnd)
    if not area or not rect:return False
    x,y=bounded_origin(rect,area,padding)
    return (x,y)==rect[:2] or move_window(hwnd,x,y)

def intersects_monitor(rect):
    """MonitorFromRect returns NULL for a rect with no physical screen overlap."""
    if not AVAILABLE:return None
    user32.MonitorFromRect.argtypes=[ctypes.POINTER(wintypes.RECT),wintypes.DWORD]
    user32.MonitorFromRect.restype=wintypes.HMONITOR
    r=wintypes.RECT(*rect)
    return bool(user32.MonitorFromRect(ctypes.byref(r),0))

def move_to_corner(hwnd,monitor,padding=0):
    area=work_area(monitor); rect=window_rect(hwnd)
    if not area or not rect:return False
    l,t,r,b=area; x,y,rx,by=content_rect(rect,padding)
    return move_window(hwnd,max(l,r-(rx-x)-30)-padding,max(t,b-(by-y)-35)-padding)
