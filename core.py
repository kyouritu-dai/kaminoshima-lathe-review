"""Bounded interpreter for a subset of FANUC-style X/Z turning commands.

Coordinates are physical (Z, X-radius) millimetres. No machine execution API.
"""
from dataclasses import dataclass, field, asdict
from decimal import Decimal
from pathlib import Path
import math,re,unicodedata

ERROR_BOUND=0.0001  # curve chord bound; never a machining allowance
NUMERIC=1e-8
NUMBER=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)'
WORDS=re.compile(r'([A-Z])\s*('+NUMBER+r')')

@dataclass
class Tool:
    code: str = '未指定'
    r: float | None = None
    z_span: float | None = None
    radial_span: float | None = None
    width_axis: str | None = None
    evidence: dict = field(default_factory=dict)

    def valid(self):
        dimensions = (self.r, self.z_span, self.radial_span)
        if any(value is None or not math.isfinite(value) for value in dimensions):
            return False
        if self.width_axis not in ('X', 'Z') or self.r < 0 or not self.z_span or not self.radial_span:
            return False
        return self.width >= 2 * self.r and self.projection >= self.r

    @property
    def width(self):
        return abs(self.radial_span if self.width_axis == 'X' else self.z_span)

    @property
    def projection(self):
        return abs(self.z_span if self.width_axis == 'X' else self.radial_span)

    @property
    def signs(self):
        return math.copysign(1, self.z_span), math.copysign(1, self.radial_span)

    def offset(self):
        """Nose centre relative to the declared reference point, in physical mm."""
        if not self.valid():
            raise ValueError('チップ寸法または幅軸が未確定です')
        z, radial = self.signs
        return z * self.r, radial * self.r

@dataclass
class Record:
    severity:str
    kind:str
    source:str
    line:int
    text:str
    message:str
    segment:int=-1
    previous:str=''
    basis:str='NC記載値／計算値'

@dataclass
class Segment:
    source:str
    line:int
    text:str
    motion:str
    start:tuple
    end:tuple
    points:list
    tool:Tool
    trace:str=''
    error:float=0.
    center:tuple|None=None
    continuity:int=0

@dataclass
class Program:
    segments:list=field(default_factory=list)
    records:list=field(default_factory=list)
    tools:list=field(default_factory=list)

def decode(path):
    with Path(path).open('rb') as source:
        raw=source.read(20_000_001)
    if len(raw)>20_000_000:raise ValueError('NCは1ファイル20MBまでです')
    for enc in ('utf-8-sig','cp932'):
        try:return raw.decode(enc)
        except UnicodeDecodeError:pass
    raise ValueError('文字コードを判別できません。UTF-8またはCP932を指定してください')

def clean(raw):
    text=unicodedata.normalize('NFKC',raw).upper()
    # Nested parentheses are common in tool comments.
    depth=0;code=[];comment=[]
    for c in text:
        if c=='(':depth+=1;continue
        if c==')':depth=max(0,depth-1);continue
        if depth:comment.append(c)
        elif c==';':comment.extend(text[text.index(';')+1:]);break
        else:code.append(c)
    return ''.join(code).strip().strip('%'),''.join(comment)

INSERT_FIELDS = {
    'R': 'r', 'Z': 'z_span', 'RADIAL': 'radial_span', 'WIDTH_AXIS': 'width_axis',
}


def metadata(comment):
    """Parse one complete, public INSERT declaration; never merge partial models."""
    declarations = list(re.finditer(r'(?<![A-Z0-9_])INSERT_([A-Z_]+)\s*(?:=\s*(\S+))?', comment))
    if not declarations:
        return None
    values = {}
    for match in declarations:
        key, raw = match.groups()
        field_name = INSERT_FIELDS.get(key)
        if field_name is None or field_name in values or raw is None:
            return {}
        if field_name == 'width_axis':
            values[field_name] = raw if raw in ('X', 'Z') else None
        elif re.fullmatch(NUMBER, raw):
            values[field_name] = float(raw)
        else:
            return {}
    return values if set(values) == set(INSERT_FIELDS.values()) else {}


def wordmap(code):
    return [(match[1], float(match[2])) for match in WORDS.finditer(code) if match[1] != 'M']


def m_codes(code):
    codes = []
    for word in WORDS.finditer(code):
        if word[1] != 'M':
            continue
        value = Decimal(word[2])
        if value != value.to_integral_value():
            raise ValueError(f'非整数のMコード M{word[2]}')
        if not 0 <= value <= 999:
            raise ValueError(f'範囲外のMコード M{word[2]}')
        codes.append(int(value))
    return codes


class ExpansionStopped(ValueError):
    def __init__(self, row, message):
        self.row = row
        super().__init__(message)


def expand(files, main, limit=50000):
    """Expand constant M98 P/L calls, retaining the source of an invalid block."""
    definitions = {}
    rows = []
    for name, text in files.items():
        lines = text.splitlines()
        starts = [i for i, raw in enumerate(lines) if re.fullmatch(r'O\s*\d+', clean(raw)[0])]
        for position, start in enumerate(starts):
            code = clean(lines[start])[0]
            key = re.search(r'\d+', code)[0].lstrip('0') or '0'
            end = starts[position + 1] if position + 1 < len(starts) else len(lines)
            definitions.setdefault(key, []).append([(name, i + 1, lines[i]) for i in range(start + 1, end)])
        if not starts and Path(name).stem.isdecimal():
            key = Path(name).stem.lstrip('0') or '0'
            definitions.setdefault(key, []).append([(name, i + 1, raw) for i, raw in enumerate(lines)])

    def run(items, stack):
        for name, line, raw in items:
            trace = ' → '.join(call for _, call in stack)
            row = name, line, raw, trace
            code, _ = clean(raw)
            if raw.count('(') != raw.count(')'):
                yield row
                continue
            try:
                codes = m_codes(code)
            except ValueError as error:
                raise ExpansionStopped(row, str(error)) from error
            if 98 in codes:
                match = re.fullmatch(r'(?:N\d+\s*)?M0*98(?:\.0*)?\s*P(\d+)\s*(?:L(\d+)\s*)?', code)
                if not match:
                    raise ExpansionStopped(row, '未対応のM98形式')
                key = match[1].lstrip('0') or '0'
                repeats = (match[2] or '1').lstrip('0') or '0'
                if len(repeats) > 4 or not 1 <= int(repeats) <= 1000:
                    raise ExpansionStopped(row, 'M98の反復回数は1～1000回まで')
                if len(stack) >= 8 or key in (program for program, _ in stack) or len(definitions.get(key, [])) != 1:
                    raise ExpansionStopped(row, f'サブO{key}が欠落、重複、循環、または呼出上限を超過')
                for index in range(int(repeats)):
                    yield from run(definitions[key][0], stack + [(key, f'{name} L{line} #{index + 1}')])
                continue
            endings = [code_number for code_number in codes if code_number in (2, 30, 99)]
            if endings:
                residual = re.sub(r'\s+', '', WORDS.sub('', code))
                other_addresses = set(address for address, _ in wordmap(code)) - {'N'}
                allowed = {0, 1, 2, 3, 4, 5, 8, 9, 30, 99}
                if len(endings) != 1 or residual or other_addresses or not set(codes) <= allowed:
                    raise ExpansionStopped(row, '終了・復帰と同じブロックに未対応の指令')
                return
            yield row

    try:
        for row in run([(main, i + 1, raw) for i, raw in enumerate(files[main].splitlines())], []):
            if len(rows) >= limit:
                raise ExpansionStopped(row, '実行展開の上限')
            rows.append(row)
    except ExpansionStopped as error:
        return rows, error
    return rows, None


def arc_points(start,end,center,motion,full=False):
    radius=math.dist(start,center);end_r=math.dist(end,center)
    if radius<=0 or abs(radius-end_r)>NUMERIC*max(1,radius):raise ValueError('円弧の開始・終了半径が不一致')
    a=math.atan2(start[1]-center[1],start[0]-center[0]);b=math.atan2(end[1]-center[1],end[0]-center[0]);sign=-1 if motion=='G02' else 1
    sweep=((b-a)*sign)%(2*math.pi)
    if full or sweep<1e-12:sweep=2*math.pi
    step=2*math.acos(max(-1.,min(1.,1-ERROR_BOUND/radius))) if radius>ERROR_BOUND else math.pi/4
    n=max(2,math.ceil(sweep/max(step,1e-8)))
    if n>20000:raise ValueError('円弧分割上限。判定不可')
    points=[(center[0]+radius*math.cos(a+sign*sweep*i/n),center[1]+radius*math.sin(a+sign*sweep*i/n)) for i in range(n+1)]
    points[0]=start;points[-1]=end
    return points,radius*(1-math.cos(sweep/n/2))

def r_center(start,end,r,motion):
    chord=math.dist(start,end)
    if chord<=NUMERIC or chord>2*abs(r)+NUMERIC:raise ValueError('R円弧が成立しません')
    mid=((start[0]+end[0])/2,(start[1]+end[1])/2);h=math.sqrt(max(0,r*r-chord*chord/4));dz=(end[0]-start[0])/chord;dx=(end[1]-start[1])/chord
    candidates=[(mid[0]-dx*h,mid[1]+dz*h),(mid[0]+dx*h,mid[1]-dz*h)]
    for c in candidates:
        a=math.atan2(start[1]-c[1],start[0]-c[0]);b=math.atan2(end[1]-c[1],end[0]-c[0]);sweep=((a-b) if motion=='G02' else (b-a))%(2*math.pi)
        if (r>=0 and sweep<=math.pi+1e-9) or (r<0 and sweep>=math.pi-1e-9):return c
    raise ValueError('R円弧の方向が不成立')

def parse(files, main, diameter=True, initial_mm=False):
    program=Program();rows,error=expand(files,main);scale=1. if initial_mm else None
    point=[None,None];motion=None;tool=Tool();tools={};blocked=False;pending=None;continuity=0
    def issue(row,msg,kind='判定不可'):
        nonlocal continuity
        continuity+=1
        program.records.append(Record('要確認',kind,row[0],row[1],row[2],msg,previous=row[3]))
    for row in rows:
        source,line,raw,trace=row;code,comment=clean(raw)
        if raw.count('(')!=raw.count(')'):
            issue(row,'跨行または不成立のコメント。以後の位置は未確定')
            point=[None,None];blocked=True;continue
        ws=wordmap(code)
        if not all(math.isfinite(v) for _,v in ws):
            issue(row,'非有限の数値');point=[None,None];blocked=True;continue
        words=dict(ws);gs=[v for a,v in ws if a=='G'];ms=m_codes(code)
        if any(sum(a==key for a,_ in ws)>1 for key in ('X','Z','U','W','I','K','R','T')):
            issue(row,'同一アドレスの重複指定');point=[None,None];blocked=True;continue
        if 'T' in words and (not words['T'].is_integer() or not 0<=words['T']<=9999):
            issue(row,'工具番号Tは0～9999の整数が必要です')
            point=[None,None];blocked=True;continue
        declared=metadata(comment)
        if 'T' in words:
            key=f'T{int(words["T"]):04d}'
            if declared is None and pending is not None:
                declared,declared_at=pending
            else:
                declared_at=f'{source} L{line}'
            pending=None
            if declared is not None:
                selected=Tool(code=key,**declared,evidence={'INSERT':declared_at})
                if not selected.valid():
                    issue(row,'チップ宣言が不完全または寸法が不正です','チップ情報不足')
                tools[key]=selected
            tool=tools.setdefault(key, Tool(code=key))
        elif declared is not None:
            if code and any(address in words for address in 'XZUWIKR'):
                issue(row,'チップ宣言は工具呼出し行またはその直前のコメント行に記入してください','チップ情報不足')
                tool=Tool(code=tool.code,evidence={'INSERT':f'{source} L{line}'})
                tools[tool.code]=tool
                pending=None
            else:
                pending=(declared,f'{source} L{line}')
        elif code:
            pending=None
        if 21 in gs:scale=1.
        if 40 in gs:blocked=False;point=[None,None]
        geometry_g={0,1,2,3,4,18,21,40,54,55,56,57,58,59,96,97,98,99}
        unsupported=[g for g in gs if g not in geometry_g and not (g==50 and not any(a in words for a in ('X','Z')))]
        residual=WORDS.sub('',code);residual=re.sub(r'[\s%]','',residual)
        unknown_address=[a for a,_ in ws if a not in 'GMNXZUWIKRTFSP']
        if unsupported or any(g in gs for g in (41,42)) or residual or unknown_address or any(m not in (0,1,3,4,5,8,9) for m in ms) or code.startswith('/'):
            if code and not re.fullmatch(r'O\s*\d+',code):issue(row,'未対応のサイクル・補正・座標/実行制御：'+code);point=[None,None];blocked=True
            continue
        if any(g in gs for g in (54,55,56,57,58,59)):
            previous=getattr(program,'frame',None);frame=next(g for g in gs if g in (54,55,56,57,58,59));program.frame=frame
            if previous is not None and frame!=previous:issue(row,'ワーク原点切替後の位置は未確定');point=[None,None]
        for g in gs:
            if g in (0,1,2,3):motion=f'G{int(g):02d}'
        if not any(a in words for a in ('X','Z','U','W','I','K','R')):continue
        if 4 in gs:continue
        if blocked:issue(row,'未解決の制御/補正以降。G40と開始位置を確定して再検証してください');continue
        if scale is None:issue(row,'NCのmm単位が未確定です。G21または単位確認が必要です');point=[None,None];continue
        end=point.copy()
        for i,a,inc in [(0,'Z','W'),(1,'X','U')]:
            factor=scale/(2 if i==1 and diameter else 1)
            if a in words and inc in words:issue(row,f'{a}/{inc}の同時指定は未対応');end[i]=None
            elif a in words:end[i]=words[a]*factor
            elif inc in words:end[i]=None if point[i] is None else point[i]+words[inc]*factor
        if any(v is None for v in point+end) or motion is None:
            issue(row,'始点・終点または移動モードが未確定。確定点だけを次の起点にします');point=end;continue
        start=tuple(point);end=tuple(end);point=list(end)
        if start==end and motion not in ('G02','G03'):continue
        try:
            points=[start,end];err=0.;center=None
            if motion in ('G02','G03'):
                if 'R' in words and any(a in words for a in ('I','K')):raise ValueError('RとI/K併記')
                if 'R' in words:center=r_center(start,end,words['R']*scale,motion)
                elif any(a in words for a in ('I','K')):center=(start[0]+words.get('K',0)*scale,start[1]+words.get('I',0)*scale)
                else:raise ValueError('円弧中心が不明')
                points,err=arc_points(start,end,center,motion,start==end)
            program.segments.append(Segment(source,line,raw,motion,start,end,points,Tool(**asdict(tool)),trace,err,center,continuity))
        except ValueError as e:issue(row,str(e));point=[None,None]
    if error is not None:
        issue(error.row,str(error)+'。この行以降の実行は未検証','実行展開停止')
    if not program.segments and not program.records:
        program.records.append(Record('要確認','移動区間なし',main,0,'','検証可能な移動区間がありません'))
    program.tools=list(tools.values())
    return program
