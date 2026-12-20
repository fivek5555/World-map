"""Qt-free, optional project records. No geometry, filesystem paths or executable objects."""
import re
from copy import deepcopy


def require(test, field):
    if not test:
        from .storage import ProjectError
        raise ProjectError('地图显示或作品配置无效 · '+field)


def fields(value, names):
    require(type(value) is dict and set(value)==set(names.split()),names)


def integer(x, a, b):
    return type(x) is int and a<=x<=b


def color(x):
    return isinstance(x,str) and re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?',x)


def text(x):
    return isinstance(x,str) and len(x)<=180 and x.replace('\u3000',' ').isprintable()


def bounds_ok(box):
    if type(box) is not list or len(box)!=4 or any(type(x) not in (int,float) for x in box):
        return False
    w,e,s,n = box
    return (-180<=w<e<=180 and -90<=s<n<=90 and min(e-w,n-s)>=.001
            and max(e-w,n-s)<=100*min(e-w,n-s))


def validate_display(d):
    fields(d,'theme mode names markers cities rivers lakes night')
    require(d['mode'] in ('automatic','political','faction','administrative'),'地图模式')
    require(d['names'] in ('automatic','always','fixed','hidden'),'国名')
    for k in ('markers','cities','rivers','lakes','night'):
        require(type(d[k]) is bool,k)
    t = d['theme']
    fields(t,'name sea land border fine region water terrain ocean shade')
    require(t['name'] in ('复古历史','简约图册','经典战略','自定义'),'主题')
    require(type(t['water']) is list and len(t['water'])==4,'水系')
    require(all(color(v) for v in [t[k] for k in ('sea','land','border','fine','region')]+t['water']),'配色')
    for key,limit in [('terrain',40),('ocean',100),('shade',20)]:
        pair = t[key]
        require(type(pair) is list and len(pair)==2 and type(pair[0]) is bool and integer(pair[1],0,limit),key)


def validate_layout(d, ids):
    limits = dict(orientation=(0,2),width=(640,16384),margin=(0,200),frame_width=(1,10),
                  symbols=(0,2),columns=(0,12),legend_side=(0,2),legend_size=(12,32),
                  opacity=(0,100),scale_size=(12,32),scale_align=(0,2))
    flags = 'paper frame legend unowned independent scale'.split()
    colors = 'background frame_color legend_color legend_bg scale_color'.split()
    labels = 'title subtitle date author'.split()
    keys = [*limits,*flags,*colors,*labels,'scope','bounds','latitude','heading','excluded']
    fields(d,' '.join(keys))
    for k,(a,b) in limits.items():
        require(integer(d[k],a,b),k)
    require(all(type(d[k]) is bool for k in flags),'开关')
    require(all(color(d[k]) for k in colors),'作品颜色')
    require(text(d['heading']),'图例标题')
    require(d['scope'] in ('custom','world') and bounds_ok(d['bounds']),'经纬度')
    require(d['scope']!='world' or d['bounds']==[-180,180,-90,90],'世界范围')
    lat = d['latitude']
    require(lat is None or type(lat) in (float,int) and -89.99<=lat<=89.99,'参考纬度')
    refs = d['excluded']
    require(type(refs) is list and all(type(k) is str and k in ids for k in refs)
            and len(set(refs))==len(refs),'图例引用')
    for k in labels:
        v = d[k]
        fields(v,'text size color align show')
        require(text(v['text']) and integer(v['size'],12,96 if k=='title' else 40)
                and color(v['color']) and integer(v['align'],0,2) and type(v['show']) is bool,k)


def validate(payload,countries,factions):
    if 'display' in payload:
        validate_display(payload['display'])
    works = payload.get('works',{})
    require(type(works) is dict and len(works)<=256,'作品列表')
    for key,record in works.items():
        require(isinstance(key,str) and re.fullmatch('[0-9a-f]{32}',key),'作品 ID')
        fields(record,'name display layout')
        require(text(record['name']) and record['name'].strip(),'作品名称')
        validate_display(record['display'])
        mode = record['display']['mode']
        require(mode!='administrative','作品地图模式')
        validate_layout(record['layout'],factions if mode=='faction' else countries)


def write(project,payload):
    if project.display is not None:
        payload['display'] = project.display
    if project.works:
        works = deepcopy(project.works)
        for item in works.values():
            ids = project.factions if item['display']['mode']=='faction' else project.countries
            layout = item['layout']
            # Keep deleted IDs only in the live editor so undo restores legend choices.
            layout['excluded'] = [k for k in layout['excluded'] if k in ids]
        payload['works'] = works
