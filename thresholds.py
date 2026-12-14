"""User-editable inspection thresholds, independent of geometry/NC parsing."""
from dataclasses import dataclass,asdict
from pathlib import Path
import json,math,os,tempfile

def number(value):
    if value is None:
        return ''
    text=str(value)
    return text[:-2] if text.endswith('.0') else text

@dataclass(frozen=True)
class Thresholds:
    angle_min: float | None = None
    angle_max: float | None = None
    height_limit: float = 0.
    intrusion_allowance: float = 0.

    def validate(self):
        angles = (self.angle_min, self.angle_max)
        if (self.angle_min is None) != (self.angle_max is None):
            raise ValueError('角度の下限・上限は両方入力するか、両方空欄にしてください')
        values = [self.height_limit, self.intrusion_allowance]
        if self.angle_min is not None:
            values.extend(angles)
        if any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) for v in values):
            raise ValueError('検査条件は有限の数値を入力してください')
        if self.angle_min is not None and not 0 <= self.angle_min <= self.angle_max <= 90:
            raise ValueError('除外角度は0～90度で、下限≦上限にしてください')
        if self.height_limit < 0 or self.intrusion_allowance < 0:
            raise ValueError('高低差・食い込み許容値は0以上の実寸mmで入力してください')
        return self

    def slope_options(self):
        return dict(angle_min=self.angle_min,angle_max=self.angle_max,height_limit=self.height_limit)

    def label(self):
        angles = 'なし' if self.angle_min is None else f'{number(self.angle_min)}～{number(self.angle_max)}°'
        return f'勾配の除外角度 {angles} ／ 高低差≦{number(self.height_limit)}mm ／ 食い込み許容≦{number(self.intrusion_allowance)}mm'


def default_path():
    base = Path(os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    return base/'LatheInspectorCandidate'/'inspection-settings.json'

def load(path):
    path=Path(path)
    if not path.exists():return Thresholds(),''
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
        if data.get('schema_version')!=1:raise ValueError('設定ファイルの形式が未対応です')
        values=data['thresholds']
        if set(values)!=set(asdict(Thresholds())):raise ValueError('設定項目が不足または不明です')
        return Thresholds(**values).validate(),''
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as e:
        return Thresholds(),f'保存済み検査条件を読み込めません。初期値を使用中：{e}'

def save(path,values):
    values.validate();path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(dict(schema_version=1,thresholds=asdict(values)),f,ensure_ascii=False,indent=2)
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
