"""Batch inspection uses the same parser/comparison as single-program inspection."""
from core import parse
from geometry import compare
from slope import inspect_slopes

def inspect_program(program,drawing,confirmed,rapid,mode='dxf',cancel=lambda:False,progress=lambda n:None,intrusion_allowance=0.,slope_options=None):
    slope_options={} if slope_options is None else slope_options
    if mode=='slope':return inspect_slopes(program,cancel,**slope_options)
    if mode not in ('dxf','combined'):raise ValueError('未対応の検査モード')
    records,matches=compare(program,drawing,confirmed,rapid,cancel=cancel,progress=progress,intrusion_allowance=intrusion_allowance)
    if mode=='combined':
        slope_records,_=inspect_slopes(program,cancel,**slope_options)
        records.extend(slope_records[len(program.records):])
    return records,matches

def result_summary(name,result):
    if isinstance(result,str):return dict(name=name,state='検査失敗',error=0,warning=0,caution=0,unknown=0,segments=0,detail=result)
    p,_,records,_,_=result
    counts={s:sum(r.severity==s for r in records) for s in ('エラー','警告','注意','要確認')}
    state='エラー・警告あり' if counts['エラー'] or counts['警告'] else '注意あり' if counts['注意'] else '要確認のみ' if counts['要確認'] else '指摘なし'
    return dict(name=name,state=state,error=counts['エラー'],warning=counts['警告'],caution=counts['注意'],unknown=counts['要確認'],segments=len(p.segments),detail='')

def inspect_all(files,drawing,manifest,options,confirmed,rapid,cancel=lambda:False,progress=lambda message:None,mode='dxf',intrusion_allowance=0.,slope_options=None):
    results={}
    for i,name in enumerate(files,1):
        if cancel():raise InterruptedError('一括検査を中止。結果は採用しません')
        progress(f'一括検査 {i}/{len(files)}：{name}')
        try:
            p=parse(files,name,**options)
            if cancel():raise InterruptedError('一括検査を中止。結果は採用しません')
            records,matches=inspect_program(p,drawing,confirmed,rapid,mode,cancel=cancel,intrusion_allowance=intrusion_allowance,slope_options=slope_options)
            results[name]=(p,drawing,records,matches,{**manifest,'main':name})
        except InterruptedError:raise
        except Exception as e:results[name]=str(e) or type(e).__name__
    if cancel():raise InterruptedError('一括検査を中止。結果は採用しません')
    return results
