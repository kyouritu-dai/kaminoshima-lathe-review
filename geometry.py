"""DXF and bounded polygonal chip-envelope comparison (not a machine digital twin)."""
from dataclasses import dataclass,field
from pathlib import Path
import math
import ezdxf
from shapely import build_area
from shapely.geometry import LineString,Point,MultiPoint,GeometryCollection,Polygon
from shapely.affinity import translate
from shapely.ops import unary_union
from shapely.prepared import prep
from core import Record,ERROR_BOUND,NUMERIC,arc_points

@dataclass
class Drawing:
    edges:list=field(default_factory=list)
    identifiers:list=field(default_factory=list)
    region:object=None
    boundary:object=None
    error:float=0.
    problems:list=field(default_factory=list)
    layers:list=field(default_factory=list)
    units:int=0

def load_dxf(path,layer='*',unit_scale=1.,z_offset=0.,r_offset=0.,flip_z=False,flip_r=False):
    if Path(path).stat().st_size>30_000_000:raise ValueError('DXFは30MBまでです')
    document=ezdxf.readfile(path);result=Drawing();result.layers=sorted({e.dxf.layer for e in document.modelspace()});result.units=document.header.get('$INSUNITS',0)
    def transform(p):return ((-p[0] if flip_z else p[0])*unit_scale+z_offset,(-p[1] if flip_r else p[1])*unit_scale+r_offset)
    def add(entity,identifier):
        kind=entity.dxftype()
        if len(result.edges)>20000:raise ValueError('DXF図形2万要素の上限')
        if kind in ('TEXT','MTEXT','DIMENSION','POINT','VIEWPORT','ATTDEF','ATTRIB'):return
        if kind in ('LWPOLYLINE','POLYLINE'):
            if kind=='POLYLINE' and not entity.is_2d_polyline:
                result.problems.append(f'{identifier}: 非平面POLYLINE');return
            for i,e in enumerate(entity.virtual_entities()):add(e,f'{identifier}/{i}')
            return
        # INSERT is deliberately not silently exploded or discarded.
        if kind not in ('LINE','ARC','CIRCLE'):
            result.problems.append(f'{identifier}: 未対応{kind}');return
        err=0.
        if kind=='LINE':
            if abs(entity.dxf.start.z)>NUMERIC or abs(entity.dxf.end.z)>NUMERIC:
                result.problems.append(f'{identifier}: DXFのXY平面以外のLINE');return
            points=[transform(entity.dxf.start),transform(entity.dxf.end)]
        else:
            normal=tuple(entity.dxf.extrusion)
            if math.dist(normal,(0,0,1))>NUMERIC or abs(entity.dxf.center.z)>NUMERIC:
                result.problems.append(f'{identifier}: 円弧の座標系が非標準');return
            center=(entity.dxf.center.x,entity.dxf.center.y);radius=entity.dxf.radius
            a=math.radians(entity.dxf.start_angle if kind=='ARC' else 0);b=math.radians(entity.dxf.end_angle if kind=='ARC' else 360)
            p=(center[0]+radius*math.cos(a),center[1]+radius*math.sin(a));q=(center[0]+radius*math.cos(b),center[1]+radius*math.sin(b))
            pts,err=arc_points(p,q,center,'G03',kind=='CIRCLE');points=[transform(p) for p in pts];err*=unit_scale
            if kind=='CIRCLE':points[-1]=points[0]
        shape=LineString(points)
        if shape.length<=NUMERIC:return
        result.edges.append(shape);result.identifiers.append(f'{entity.dxf.layer}/{identifier}');result.error=max(result.error,err)
    for e in document.modelspace():
        if layer=='*' or e.dxf.layer==layer:add(e,str(e.dxf.handle))
    if not result.edges:raise ValueError('選択レイヤーに対応する加工線がありません')
    result.boundary=unary_union(result.edges);result.region=build_area(result.boundary)
    if not result.boundary.is_simple:result.problems.append('交点・重複・自己交差の可能性。製品領域を確認してください')
    if result.region.is_empty:result.problems.append('閉じた製品領域なし。接触比較のみ、削り込み判定不可')
    else:
        leftover=result.boundary.difference(result.region.boundary.buffer(NUMERIC))
        if leftover.length>NUMERIC:result.problems.append('閉じた製品領域に含まれない線があります。レイヤー/輪郭を選択してください')
    return result

def chip_sweep(segment, at=None, rapid_unknown=False):
    tool = segment.tool
    if not tool.valid():
        raise ValueError('チップ寸法または幅軸が未確定です')
    width, projection, radius = tool.width, tool.projection, tool.r
    if radius:
        left, left_error = arc_points((-width, radius), (-width + radius, 0), (-width + radius, radius), 'G03')
        right, right_error = arc_points((-radius, 0), (0, radius), (-radius, radius), 'G03')
        ring = [(0, radius), (0, projection), (-width, projection), *left, (-radius, 0), *right]
        error = max(left_error, right_error)
    else:
        ring = [(0, 0), (0, projection), (-width, projection), (-width, 0)]
        error = 0.
    z_sign, radial_sign = tool.signs
    if tool.width_axis == 'X':
        ring = [(z_sign * radial, -radial_sign * z) for z, radial in ring]
    else:
        ring = [(-z_sign * z, radial_sign * radial) for z, radial in ring]

    if at is not None:
        shape = translate(Polygon(ring), at[0], at[1])
    elif rapid_unknown:
        start, end = segment.start, segment.end
        shape = MultiPoint([
            (z + dz, radial + dr)
            for z in (start[0], end[0]) for radial in (start[1], end[1])
            for dz, dr in ring
        ]).convex_hull
    else:
        shape = unary_union([
            MultiPoint([(p[0] + dz, p[1] + dr) for p in (start, end) for dz, dr in ring]).convex_hull
            for start, end in zip(segment.points, segment.points[1:])
        ])

    margin = error + (segment.error if at is None else 0.) + NUMERIC
    return shape.buffer(-margin), shape.buffer(margin, join_style='mitre')


def departing_from_boundary(segment,drawing,inner,outer,can_region=False):
    """Exclude initial contact only when the entire model sweep separates.

    Uses the same conservative G00 sweep as the caller. A start on a line
    alone does not excuse penetration, another contact, or an uncertain end.
    """
    eps=drawing.error+NUMERIC
    if Point(segment.start).distance(drawing.boundary)>eps:return False
    initial_inner,initial_outer=chip_sweep(segment,at=segment.start)
    _,end_outer=chip_sweep(segment,at=segment.end)
    if end_outer.distance(drawing.boundary)<=eps:return False
    if initial_inner.buffer(-eps).intersection(drawing.boundary).length>NUMERIC:return False
    if inner.buffer(-eps).intersection(drawing.boundary).length>NUMERIC:return False
    if can_region and inner.intersection(drawing.region.buffer(-eps)).area>NUMERIC**2:return False
    contacts=outer.intersection(drawing.boundary.buffer(eps))
    return contacts.difference(initial_outer.buffer(eps+4*NUMERIC)).is_empty


def same_trace(previous,current):
    """Full immediately preceding command trace only, including reverse traversal.

    No geometric tolerance, historical search, partial overlap or point crossing.
    Arc centres retain their analytic values; tessellation is not an equality test.
    """
    if previous.continuity!=current.continuity:return False
    forward=previous.start==current.start and previous.end==current.end
    reverse=previous.start==current.end and previous.end==current.start
    if previous.center is None and current.center is None:return forward or reverse
    if previous.center is None or current.center is None or previous.center!=current.center:return False
    return (forward and previous.motion==current.motion) or (reverse and previous.motion!=current.motion)


def tool_support(tool,nz,nr):
    """Exact support of the declared chip model, without circle tessellation."""
    zs, xs = tool.signs
    a, b = (nz * zs, nr * xs) if tool.width_axis == 'X' else (nr * xs, nz * zs)
    r, w, h = tool.r, tool.width, tool.projection
    # Canonical coordinates: projection>=0, width>=0, rounded front at 0.
    result=max(a*x+b*y for x,y in ((h,0),(h,w),(0,r),(r,0),(0,w-r),(r,w)))
    if r:
        angle=math.atan2(b,a)%(2*math.pi)
        for cy,start,end in ((r,math.pi,1.5*math.pi),(w-r,.5*math.pi,math.pi)):
            if start<=angle<=end:result=max(result,a*r+b*cy+r*math.hypot(a,b))
    return result


def product_support_faces(region):
    """Global separating faces, built once per comparison (linear query cost)."""
    hull=region.convex_hull
    if hull.geom_type!='Polygon':return []
    ring=list(hull.exterior.coords);ccw=hull.exterior.is_ccw;faces=[]
    for p,q in zip(ring,ring[1:]):
        dz,dr=q[0]-p[0],q[1]-p[1];length=math.hypot(dz,dr)
        if length<=NUMERIC:continue
        nz,nr=(dr/length,-dz/length) if ccw else (-dr/length,dz/length)
        faces.append((nz,nr,nz*p[0]+nr*p[1]))
    return faces


def g01_boundary_contact_only(segment,drawing,faces=None):
    """Prove straight-face tangency using exact chip (including nose) support.

    Curved/uncertain DXF and concave contacts without a separating global
    product face retain an uncertainty item. Repeat-path notices are separate.
    """
    if segment.motion!='G01' or segment.error or drawing.error or drawing.region.is_empty:return False
    if faces is None:faces=product_support_faces(drawing.region)
    for nz,nr,plane in faces:
        base=min(nz*z+nr*r for z,r in (segment.start,segment.end))
        tool_low=base-tool_support(segment.tool,-nz,-nr)
        if abs(tool_low-plane)<=NUMERIC:return True
    return False


def within_allowance(segment,drawing,tolerance,faces,rapid_unknown=False):
    """Exact straight-face support proof; no rounding of tool dimensions.

    Closed product: the full swept chip lies outside a face offset inward by
    tolerance. Open straight line: one side's entry is at most tolerance.
    Curved DXF retains the inner/outer error-band comparison instead.
    """
    if drawing.error or not segment.tool.valid():return False
    points=segment.points
    if rapid_unknown:
        points=[(z,r) for z in (segment.start[0],segment.end[0]) for r in (segment.start[1],segment.end[1])]
    if faces:
        for nz,nr,plane in faces:
            low=min(nz*z+nr*r for z,r in points)-tool_support(segment.tool,-nz,-nr)-segment.error
            if low>=plane-tolerance-NUMERIC:return True
    elif drawing.boundary.geom_type=='LineString' and len(drawing.boundary.coords)==2:
        a,b=drawing.boundary.coords;dz,dr=b[0]-a[0],b[1]-a[1];length=math.hypot(dz,dr)
        if length<=NUMERIC:return False
        nz,nr=dr/length,-dz/length;plane=nz*a[0]+nr*a[1]
        low=min(nz*z+nr*r for z,r in points)-tool_support(segment.tool,-nz,-nr)-segment.error
        high=max(nz*z+nr*r for z,r in points)+tool_support(segment.tool,nz,nr)+segment.error
        return low>=plane-tolerance-NUMERIC or high<=plane+tolerance+NUMERIC
    return False


def compare(program,drawing,confirmed=False,rapid_mode='unknown',cancel=lambda:False,progress=lambda n:None,intrusion_allowance=0.):
    if not math.isfinite(intrusion_allowance) or intrusion_allowance<0:raise ValueError('食い込み除外値は0以上の有限mm値が必要です')
    records=list(program.records);matches=[];paths=[LineString(s.points) for s in program.segments]
    if not paths and not any(record.kind=='移動区間なし' for record in records):records.append(Record('要確認','移動区間なし','NC',0,'','検証可能な移動区間がありません'))
    boundary=drawing.boundary;region=drawing.region
    # Build once per analysis, not once for every rapid motion.
    boundary_band=prep(boundary.buffer(drawing.error+NUMERIC))
    if not confirmed:records.append(Record('要確認','設定未確認','DXF',0,'','原点・単位・製品側・チップ包絡モデルを画面で確認してください'))
    if drawing.problems:records.extend(Record('要確認','DXF形状','DXF',0,'',p) for p in drawing.problems)
    can_region=confirmed and not drawing.problems and not region.is_empty
    deep_region=region.buffer(-(intrusion_allowance+drawing.error+NUMERIC)) if can_region else GeometryCollection()
    possible_region=region.buffer(-max(0.,intrusion_allowance-drawing.error-NUMERIC)) if can_region and intrusion_allowance else region
    support_faces=product_support_faces(region) if can_region and drawing.error==0 else []
    if rapid_mode=='unknown' and any(s.motion=='G00' for s in program.segments):records.append(Record('要確認','G00経路未確認','NC',0,'','軸独立移動を含む矩形領域で保守的に警告。描画線は直線の参考表示です'))
    for i,(seg,path) in enumerate(zip(program.segments,paths)):
        if cancel():raise InterruptedError('検証を中止しました')
        progress(i+1)
        def issue(severity,kind,msg,previous='',basis='計算値／チップ推定包絡モデル'):
            basis+=f' / 食い込み除外≤{intrusion_allowance:.9g}mm（利用者指定・実寸） / {seg.tool.code} R={seg.tool.r} Z寸法={seg.tool.z_span} 半径方向寸法={seg.tool.radial_span} 幅軸={seg.tool.width_axis} / 情報行={seg.tool.evidence} / 呼出={seg.trace or "メイン"} / 円弧弦誤差≤{seg.error+drawing.error:.9g}mm'
            records.append(Record(severity,kind,seg.source,seg.line,seg.text,msg,i,previous,basis))
        distance=path.distance(boundary)
        # Exact straight boundary overlap / contact, approximate arcs explicitly named.
        contact=path.intersection(boundary)
        if seg.motion!='G00' and (not contact.is_empty or distance<=seg.error+drawing.error+NUMERIC):
            exact=not contact.is_empty and seg.error==0 and drawing.error==0
            label='輪郭一致区間' if exact and contact.length>NUMERIC else '点接触' if exact else '円弧/数値境界の接触候補'
            matches.append(Record('一致' if exact else '要確認',label,seg.source,seg.line,seg.text,f'{label}：DXFとの最短距離 {distance:.9g} mm',i,basis='NC指令点とDXF／工具全体の非干渉ではない'))
        point_intersection=path.intersection(deep_region) if can_region else GeometryCollection()
        allowance_proven=bool(intrusion_allowance and within_allowance(seg,drawing,intrusion_allowance,support_faces,seg.motion=='G00' and rapid_mode=='unknown'))
        boundary_only=True if allowance_proven else None
        if not allowance_proven and seg.motion=='G01' and point_intersection.length>NUMERIC and seg.tool.valid():
            boundary_only=g01_boundary_contact_only(seg,drawing,support_faces)
        if seg.motion!='G00' and point_intersection.length>NUMERIC and not boundary_only:
            issue('エラー','削り込み過ぎ（指令点）','NC指令軌跡が、確認した製品保持領域の内部へ進入')
        if not seg.tool.valid():issue('要確認','チップ情報不足','INSERT宣言がないか、寸法・幅軸が不正です。工具包絡は未判定')
        else:
            inner,outer=chip_sweep(seg,rapid_unknown=seg.motion=='G00' and rapid_mode=='unknown')
            intrusion=inner.intersection(deep_region) if can_region else GeometryCollection()
            has_intrusion=intrusion.area>NUMERIC**2
            if allowance_proven:has_intrusion=False
            allowed_outer=outer.buffer(-intrusion_allowance) if intrusion_allowance else outer
            if seg.motion=='G00':
                if not allowance_proven and (boundary_band.intersects(allowed_outer) or (can_region and outer.intersects(possible_region))):
                    if not departing_from_boundary(seg,drawing,inner,outer,can_region):
                        issue('警告','G00干渉候補','チップ推定包絡'+('／想定移動矩形' if rapid_mode=='unknown' else '／直線経路')+f'がDXF境界または製品領域と接触・交差。始点接触のみの退避条件は不成立（始点NC−DXF距離 {Point(seg.start).distance(boundary):.9g}mm）。位置合わせと工具全体の経路を確認してください')
            elif has_intrusion:issue('エラー','削り込み過ぎ（チップ包絡）','宣言寸法と基準点に基づくチップ推定包絡が製品保持領域へ進入。ホルダー形状は未登録')
            elif can_region and outer.intersects(possible_region):
                if boundary_only is None:boundary_only=g01_boundary_contact_only(seg,drawing,support_faces)
                if not boundary_only:issue('注意','接触/数値境界',f'チップ包絡の外側誤差帯が食い込み除外値{intrusion_allowance:.9g}mmの境界に接触。除外値以内と確定できないため要確認')
            if seg.motion!='G00' and not has_intrusion and not allowance_proven:
                # Boundary inside the envelope is detectable even for an open DXF.
                # Mere tangency is excluded; holding side/overcut remains unknown.
                interior=inner.buffer(-(intrusion_allowance+drawing.error+NUMERIC))
                if interior.intersection(boundary).length>NUMERIC:
                    issue('警告','切削チップ干渉候補','チップ推定包絡の内部にDXF線が入り込みます。保持側未確定なら削り込み量や可否は確定できません')
                elif intrusion_allowance and not can_region and boundary_band.intersects(allowed_outer):
                    issue('要確認','食い込み除外境界','円弧/チップ近似誤差帯が除外値の境界に接触。除外値以内と確定できません。製品保持側も未確定です')
        if seg.motion!='G00' and i and same_trace(program.segments[i-1],seg):
            prev=program.segments[i-1]
            issue('注意','同一位置の再通過','直前に動いた軌跡全体と完全一致（逆向きも含む）。部分重複・交点・過去区間は対象外',f'{prev.source} L{prev.line} {prev.trace}',basis='計算値／NC指令軌跡の完全一致')
    return records,matches
