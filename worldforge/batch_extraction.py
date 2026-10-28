"""Bounded, cancellable color-component proposals; no Qt or project mutations."""
from dataclasses import dataclass, replace
from math import isfinite
from time import perf_counter
import cv2
import numpy as np
from shapely import STRtree
from .boundary_extraction import ExtractionOptions, vectorize_mask
from .custom_geography import geometry


class BatchCancelled(Exception):
    pass


@dataclass(frozen=True)
class BatchOptions:
    tolerance: int = 20
    min_area: int = 300
    edge_threshold: int = 60  # zero disables Canny barriers
    boundary_close: int = 1
    text_hole_area: int = 64
    simplify: float = .75
    max_fraction: float = .7
    max_candidates: int = 128

    def validate(self):
        if (type(self.tolerance) is not int or not 2<=self.tolerance<=80
            or type(self.min_area) is not int or not 9<=self.min_area<=4_000_000
            or type(self.edge_threshold) is not int or not 0<=self.edge_threshold<=240
            or type(self.boundary_close) is not int or not 0<=self.boundary_close<=3
            or type(self.text_hole_area) is not int or not 0<=self.text_hole_area<=20000
            or type(self.simplify) not in (int,float) or not isfinite(self.simplify) or not 0<=self.simplify<=5
            or type(self.max_fraction) not in (int,float) or not .1<=self.max_fraction<=.9
            or type(self.max_candidates) is not int or not 1<=self.max_candidates<=128):
            raise ValueError('批量参数超出范围')


@dataclass(frozen=True)
class BatchCandidate:
    number: int
    extraction: object
    seed: tuple
    warnings: tuple[str,...]
    blocked: bool = False


@dataclass(frozen=True)
class BatchResult:
    candidates: tuple[BatchCandidate,...]
    issues: tuple[str,...]
    elapsed: float
    inspected_components: int
    roi: tuple
    incomplete: bool = False


def extract_batch(rgb, roi, coefficients, options=BatchOptions(), *, existing=(), cancelled=lambda:False, progress=lambda p,s:None):
    """RGB is an owned ROI copy; roi is its original-image (x,y,w,h).

    Quantized encoded-Lab colors + 4-connected components, optionally split by
    Canny ink barriers. Disconnected components are NEVER merged by color.
    Color bins do not infer administrative meaning or separate same-color areas
    without a visible barrier. Every surviving proposal needs explicit review.
    """
    start=perf_counter()
    options.validate()
    def checkpoint(p, text):
        if cancelled(): raise BatchCancelled('识别已取消；未创建地块')
        progress(p,text)
    if (not isinstance(rgb,np.ndarray) or rgb.dtype!=np.uint8 or rgb.ndim!=3 or rgb.shape[2]!=3
        or len(roi)!=4 or any(type(v) is not int for v in roi) or min(roi[:2])<0
        or tuple(rgb.shape[:2])!=(roi[3],roi[2]) or min(roi[2:])<8 or roi[2]*roi[3]>4_000_000
        or len(coefficients)!=6 or any(type(v) not in (int,float) or not isfinite(v) for v in coefficients)
        or abs(coefficients[0]*coefficients[4]-coefficients[1]*coefficients[3])<1e-14):
        raise ValueError('需要有效ROI（最多400万像素）、RGB副本及非退化配准变换')
    checkpoint(1,'分析颜色与边界')
    lab=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB)
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    valid=gray>35  # exclude near-black print/ink; not a semantic ocean classifier
    if options.edge_threshold:
        edges=cv2.Canny(gray,options.edge_threshold,min(255,options.edge_threshold*2))
        if options.boundary_close:
            kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(options.boundary_close*2+1,)*2)
            edges=cv2.morphologyEx(edges,cv2.MORPH_CLOSE,kernel)
        valid &= edges==0
    bins=(lab.astype(np.uint32)//options.tolerance)
    codes=(bins[:,:,0]<<16)|(bins[:,:,1]<<8)|bins[:,:,2]
    codes[~valid]=0xffffffff
    del bins,lab,gray
    palette,counts=np.unique(codes,return_counts=True)
    palette=sorted(((int(c),int(n)) for c,n in zip(palette,counts) if c!=0xffffffff and n>=options.min_area),key=lambda c:(-c[1],c[0]))
    issues=[]; incomplete=False
    if len(palette)>96:
        issues.append('有效颜色超过96种，仅分析面积最大的96类；请缩小范围或提高最小面积。')
        incomplete=True
        palette=palette[:96]
    if not palette: issues.append('没有达到最小面积的颜色区域，请调整范围、容差或最小面积。')
    checkpoint(12,'建立候选连通域')
    existing_shapes=[geometry(f) for f in existing]
    existing_tree=STRtree(existing_shapes)
    proposals=[]; inspected=0; vertices=0
    limit=False
    for index,(color,_) in enumerate(palette):
        checkpoint(12+int(index/max(1,len(palette))*75),f'颜色 {index+1}/{len(palette)}')
        n,labels,stats,_=cv2.connectedComponentsWithStats((codes==color).astype(np.uint8),connectivity=4)
        eligible=np.flatnonzero(stats[1:,cv2.CC_STAT_AREA]>=options.min_area)+1
        for label in eligible:
            checkpoint(12+int(index/max(1,len(palette))*75),f'检查连通区域 {inspected+1}')
            x,y,w,h,area=map(int,stats[label])
            if area<options.min_area: continue
            inspected+=1
            if inspected>2048:
                issues.append('检查达到2048个连通域上限，已停止；结果不完整。'); incomplete=True; limit=True; break
            if x==0 or y==0 or x+w==roi[2] or y+h==roi[3]:
                issues.append(f'区域{inspected}触及ROI边缘，可能为海洋/背景或截断地区，未生成有效候选。')
                continue
            if area>roi[2]*roi[3]*options.max_fraction:
                incomplete=True
                issues.append(f'区域{inspected}面积异常过大，可能为背景或连通泄漏，需人工处理。')
                continue
            local=(labels[y:y+h,x:x+w]==label).astype(np.uint8)
            distance=cv2.distanceTransform(local,cv2.DIST_L2,3)
            v,u=np.unravel_index(int(distance.argmax()),distance.shape)
            seed=(float(roi[0]+x+u),float(roi[1]+y+v))
            try:
                proposal=vectorize_mask(local,(roi[0]+x,roi[1]+y),coefficients,
                                        ExtractionOptions(closing=0,text_hole_area=options.text_hole_area,simplify=options.simplify))
            except (ValueError,RuntimeError) as exc:
                incomplete=True
                issues.append(f'区域{inspected}矢量化失败：{exc}')
                continue
            warning=['待人工审核：颜色连通不证明历史行政边界；同色相邻且无界线的地区无法可靠分离。']
            if area>roi[2]*roi[3]*.25: warning.append('大面积连通区域，可能含未分离邻区或海洋。')
            if area/(w*h)>.94: warning.append('近矩形区域，可能是图例/色块框；请人工辨别。')
            warning.extend(proposal.warnings)
            blocked=False
            for hit in existing_tree.query(proposal.geography):
                shape=existing_shapes[int(hit)]
                if proposal.geography.intersection(shape).area>1e-9:
                    blocked=True; warning.append('与已有地块重叠或重复，禁止创建；请取消该候选。'); break
            for j,other in enumerate(proposals):
                if proposal.geography.intersection(other.extraction.geography).area>1e-9:
                    blocked=True
                    warning.append('候选之间重叠/疑似重复，禁止创建；请调整小孔参数或识别范围。')
                    proposals[j]=replace(other,blocked=True,warnings=other.warnings+('与其他候选重叠，禁止创建。',))
            parts=proposal.pixel_geometry.geoms if proposal.pixel_geometry.geom_type=='MultiPolygon' else (proposal.pixel_geometry,)
            vertices+=sum(len(p.exterior.coords)+sum(len(r.coords) for r in p.interiors) for p in parts)
            if vertices>500000:
                issues.append('候选总顶点超过50万，已停止；结果不完整。'); incomplete=True; limit=True; break
            proposals.append(BatchCandidate(len(proposals)+1,replace(proposal,warnings=tuple(warning)),seed,tuple(warning),blocked))
            if len(proposals)>=options.max_candidates:
                issues.append('达到候选数量上限，已停止；结果可能不完整。'); incomplete=True; limit=True; break
        if limit: break
    checkpoint(100,'候选就绪，等待逐项人工审核')
    return BatchResult(tuple(proposals),tuple(issues),perf_counter()-start,inspected,roi,incomplete)
