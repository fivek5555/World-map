"""One global layout, exact vector rendering and bounded PNG scanline output."""
import os
import struct
import zlib
from PySide6.QtGui import QImage
from .map_export import render_map, prepare_labels
from .atlas import compose, page_plan, entries

STRIP = 512
BLEED = 24
SMALL = 6_000_000


def dimensions(rect,edge):
    if not 640<=edge<=16384 or rect.isEmpty():
        raise ValueError('请检查输出长边和地图范围')
    scale = edge/max(rect.width(),rect.height())
    w,h = round(rect.width()*scale),round(rect.height()*scale)
    if min(w,h)<1:
        raise ValueError('请调整地图范围')
    return w,h


def estimate(size):
    w,h = size
    rows = h if w*h<=SMALL else min(h,STRIP+2*BLEED)
    return (f'{w:,} × {h:,} px · {w*h:,} 像素\n'
            f'像素缓冲约 {1+w*rows*12//1048576} MiB，另需独立地图进程内存')


def chunk(f,kind,data):
    f.write(struct.pack('>I',len(data)))
    f.write(kind)
    f.write(data)
    f.write(struct.pack('>I',zlib.crc32(data,zlib.crc32(kind))))


def encode(f,size,render,progress,strip=STRIP):
    w,h = size
    f.write(b'\x89PNG\r\n\x1a\n')
    chunk(f,b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))
    z = zlib.compressobj(3)
    for y in range(0,h,strip):
        end = min(h,y+strip)
        top,bottom = max(0,y-BLEED),min(h,end+BLEED)
        image = render(top,bottom-top,y,end)
        if image.isNull() or image.width()!=w or image.height()!=bottom-top:
            raise ValueError('输出条带尺寸错误或内存不足')
        if not y:
            for k in image.textKeys():
                chunk(f,b'iTXt',k.encode('latin1')+bytes(5)+image.text(k).encode())
        progress('编码并保存 PNG',y,end)
        rgba = image.convertToFormat(QImage.Format_RGBA8888)
        if rgba.isNull():
            raise MemoryError('无法分配 PNG 编码缓冲')
        raw = rgba.constBits()
        stride = rgba.bytesPerLine()
        for i in range(y-top,end-top):
            buf = z.compress(b'\0'+raw[i*stride:i*stride+w*4].tobytes())
            if buf:
                chunk(f,b'IDAT',buf)
        del raw,rgba,image
    chunk(f,b'IDAT',z.flush())
    chunk(f,b'IEND',b'')
    f.flush()
    os.fsync(f.fileno())


def output(view,source,edge,spec,path,notify,expected=None,*,force_strip=False):
    catalog = entries(view,source) if spec else {}
    page = page_plan(view,spec,source,catalog) if spec else None
    size = page.size if page else dimensions(source,edge)
    if expected and tuple(expected)!=size:
        raise ValueError('图例或尺寸已改变，请重新预览')
    w,h = size
    mw,mh = (page.mw,page.mh) if page else size
    plan = {'labels':prepare_labels(view,source,mw,mh), 'height':mh}

    def progress(stage,y,end):
        notify(stage,10+int(88*y/h),size)

    def render(top,rows,y,end):
        progress('渲染地图',y,end)
        if spec:
            return compose(view,spec,source,catalog,page=page,plan=plan,offset=top,rows=rows,
                           composed=lambda:progress('组合作品排版',y,end))
        return render_map(view,source,w,plan=plan,offset=top,rows=rows)

    if w*h<=SMALL and not force_strip:
        img = render(0,h,0,h)
        notify('编码并保存 PNG',85,size)
        if not img.save(str(path),'PNG'):
            raise OSError('PNG 写入失败，请检查磁盘空间')
    else:
        with open(path,'xb') as f:
            encode(f,size,render,progress)
    notify('等待安全保存',99,size)
    return size
