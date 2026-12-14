"""Local two-axis inspection GUI."""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import math
import queue
import threading
from dataclasses import asdict
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from tkinter.scrolledtext import ScrolledText
from core import parse,decode
from batch import inspect_all,result_summary,inspect_program
from picking import TrajectoryIndex
from thresholds import Thresholds,number,default_path,load as load_thresholds,save as save_thresholds
from geometry import load_dxf,chip_sweep,Drawing
from shapely.geometry import GeometryCollection

APP_DIR=Path(__file__).resolve().parent
APP_NAME = 'Kaminoshima Lathe Review'
VERSION='0.1.0-candidate'
COLORS={'エラー':'#ff7979','警告':'#ffbd69','注意':'#ffe19a','要確認':'#ceacff','一致':'#8cdda3','情報':'#b9cddd'}

class App:
    def __init__(self,root,settings_path=None):
        self.threshold_path=Path(settings_path) if settings_path is not None else default_path()
        self.thresholds,self.settings_warning=load_thresholds(self.threshold_path)
        self.threshold_dialog=None
        self.threshold_summary=tk.StringVar(value=self.thresholds.label())
        self.root=root;self.root.title(f'{APP_NAME} — 2軸旋削 NC・DXF照合');root.geometry('1480x980');root.minsize(1120,760)
        self._pick_program=None;self._trajectory_index=None;self._last_pick=None;self.batch_results={};self.restoring=False;self.files={};self.dxf=None;self.program=None;self.drawing=None;self.records=[];self.matches=[];self.busy=False;self.dirty=True;self.cancel=threading.Event();self.jobs=queue.Queue();self.current=0;self.fraction=0.;self.playing=False;self.job=None;self.scale=1.;self.pan=[0.,0.];self.draw_generation=0;self.closing=False
        self.inspection_mode=tk.StringVar(value="勾配＋DXF干渉（同時）");self.main=tk.StringVar();self.layer=tk.StringVar(value='*');self.units=tk.StringVar(value='ヘッダ指定');self.nc_mm=tk.BooleanVar(value=False);self.diameter=tk.BooleanVar(value=True);self.rapid=tk.StringVar(value='未確認（矩形警告）');self.zoff=tk.StringVar(value='0');self.roff=tk.StringVar(value='0');self.flipz=tk.BooleanVar(value=False);self.flipr=tk.BooleanVar(value=False);self.confirmed=tk.BooleanVar(value=False);self.speed=tk.DoubleVar(value=1.);self.source_name=tk.StringVar();self.status=tk.StringVar(value='NC一式とDXFを開いてください。初回は「サンプル」で操作を確認できます。');self.context=tk.StringVar(value='対象NC・工具：未選択');self.summary=tk.StringVar(value='未検証');self.point=tk.StringVar(value='Z — / X —');self.filelabels=tk.StringVar(value='NC未選択 / DXF未選択')
        style=ttk.Style(root);style.theme_use('clam');style.configure('.',background='#243142',foreground='#e6eef7',font=('Yu Gothic UI',11));style.configure('TButton',padding=(10,6));style.configure('TLabel',background='#243142',foreground='#e6eef7');style.configure('TFrame',background='#243142');style.configure('Treeview',background='#1b2533',fieldbackground='#1b2533',foreground='#e6eef7',rowheight=28);style.configure('Treeview.Heading',background='#35485d',foreground='#e6eef7');style.map('Treeview',background=[('selected','#245e88')]);root.configure(background='#243142')
        style.configure('TButton',background='#34485c',foreground='#e6eef7');style.map('TButton',background=[('pressed','#195683'),('active','#416a8c')],foreground=[('disabled','#9aabbc'),('active','#ffffff')])
        style.configure('TCombobox',fieldbackground='#1b2533',background='#34485c',foreground='#e6eef7');style.map('TCombobox',fieldbackground=[('readonly','#1b2533')],foreground=[('readonly','#e6eef7')],selectforeground=[('readonly','#ffffff')],selectbackground=[('readonly','#245e88')])
        style.configure('TNotebook',background='#243142');style.configure('TNotebook.Tab',background='#34485c',foreground='#e6eef7',padding=(12,5));style.map('TNotebook.Tab',background=[('selected','#245e88'),('active','#416a8c')],foreground=[('selected','#ffffff'),('active','#ffffff')])
        header=ttk.Frame(root,padding=(10,5));header.pack(fill='x')
        title=ttk.Frame(header);title.pack(side='left');ttk.Label(title,text=APP_NAME,font=('Yu Gothic UI',21,'bold')).pack(anchor='w');ttk.Label(title,text='2軸旋削 / FANUC系の一部 / DXFとチップ包絡の照合').pack(anchor='w')
        ttk.Button(header,text='使い方・判定範囲',command=self.help).pack(side='right');ttk.Button(header,text='結果保存',command=self.export).pack(side='right',padx=5)
        actions=ttk.Frame(root,padding=(10,3));actions.pack(fill='x');self.input_buttons=[]
        for text,command in [('① NC一式を開く',self.open_nc),('② DXFを開く',self.open_dxf),('サンプル',self.sample)]:
            b=ttk.Button(actions,text=text,command=command);b.pack(side='left',padx=3);self.input_buttons.append(b)
        self.check=ttk.Button(actions,text='③ 検証する',command=self.analyze);self.check.pack(side='left',padx=8)
        self.batch_check=ttk.Button(actions,text='一括検査',command=lambda:self.analyze(batch=True));self.batch_check.pack(side='left',padx=3)
        ttk.Button(actions,text='中止',command=lambda:self.cancel.set()).pack(side='left')
        self.settings=ttk.Frame(root,padding=8);self.settings_open=False;ttk.Button(actions,text='位置合わせ・設定',command=self.toggle_settings).pack(side='left',padx=5)
        ttk.Label(actions,textvariable=self.filelabels).pack(side='left',padx=8)
        info=ttk.Frame(root,padding=(12,3));info.pack(fill='x');ttk.Label(info,textvariable=self.context,font=('Yu Gothic UI',12,'bold')).pack(anchor='w');ttk.Label(info,textvariable=self.summary,foreground='#ffd28e').pack(anchor='w');ttk.Label(info,textvariable=self.status,wraplength=1300).pack(anchor='w')
        split=ttk.Panedwindow(root,orient='vertical');split.pack(fill='both',expand=True,padx=8);self.split=split
        upper=ttk.Panedwindow(split,orient='horizontal');split.add(upper,weight=4)
        plot=ttk.Frame(upper);upper.add(plot,weight=3);self.canvas=tk.Canvas(plot,bg='#17212d',highlightthickness=0,height=440);self.canvas.pack(fill='both',expand=True);self.canvas.bind('<Configure>',lambda e:self.draw());self.canvas.bind('<MouseWheel>',self.zoom);self.canvas.bind('<ButtonPress-3>',lambda e:setattr(self,'drag',(e.x,e.y)));self.canvas.bind('<B3-Motion>',self.drag_move);self.canvas.bind('<ButtonPress-1>',self.zoom_start);self.canvas.bind('<B1-Motion>',self.zoom_drag);self.canvas.bind('<ButtonRelease-1>',self.zoom_end)
        ttk.Label(plot,text='DXF横＝Z＋→ / 縦＝X半径＋↑　紫：チップ推定包絡　破線：G00指令点の参考線').pack(side='bottom',fill='x',before=self.canvas)
        source=ttk.Frame(upper);upper.add(source,weight=2);self.source_combo=ttk.Combobox(source,textvariable=self.source_name,state='readonly');self.source_combo.pack(fill='x');self.source_combo.bind('<<ComboboxSelected>>',lambda e:self.show_source());self.nc=ScrolledText(source,wrap='none',font=('Consolas',11),background='#152333',foreground='#bedbb5',insertbackground='white',width=48);self.nc.pack(fill='both',expand=True);self.nc.configure(state='disabled');self.nc.tag_configure('active',background='#89551d',foreground='white');self.nc.bind('<ButtonRelease-1>',self.nc_click)
        playback=ttk.Frame(plot,padding=(0,4));playback.pack(side='bottom',fill='x',before=self.canvas);self.playback_buttons=[]
        for text,command in [('▶ 再生',self.play),('一時停止',self.pause),('◀ 前行',lambda:self.step(-1)),('次行 ▶',lambda:self.step(1)),('次の指摘',self.next_issue),('全体表示',self.fit)]:
            button=ttk.Button(playback,text=text,command=command);button.pack(side='left',padx=2);self.playback_buttons.append(button)
        speedbar=ttk.Frame(plot,padding=(3,2));speedbar.pack(side='bottom',fill='x',before=self.canvas)
        ttk.Label(speedbar,text='再生速度（表示倍率）').pack(side='left')
        ttk.Scale(speedbar,variable=self.speed,from_=0.1,to=20,length=170).pack(side='left',padx=5)
        self.speed_display=tk.StringVar(value='1.00×');ttk.Label(speedbar,textvariable=self.speed_display,width=7).pack(side='left')
        self.speed.trace_add('write',lambda *_:self.speed_display.set(f'{self.speed.get():.2f}×'))
        self.speed_presets=ttk.Combobox(speedbar,state='readonly',width=7,values=['0.1×','0.25×','0.5×','1×','2×','5×','10×','20×']);self.speed_presets.set('倍率選択');self.speed_presets.pack(side='left',padx=3)
        self.speed_presets.bind('<<ComboboxSelected>>',lambda e:self.speed.set(float(self.speed_presets.get().rstrip('×'))))
        ttk.Button(speedbar,text='1×に戻す',command=lambda:self.speed.set(1.)).pack(side='left',padx=3)
        ttk.Label(plot,textvariable=self.point,font=('Consolas',11)).pack(side='bottom',fill='x',before=self.canvas)
        lower=ttk.Notebook(split);split.add(lower,weight=2);self.tabs=lower;self.tables={};self.row_records={}
        for name,cols in [('指摘行',('区分','種類','元NC','行','内容')),('DXF一致行',('区分','種類','元NC','行','内容')),('チップ情報',('工具','R','Z寸法','半径寸法','幅軸','チップ状態','根拠'))]:
            frame=ttk.Frame(lower);lower.add(frame,text=name);tree=ttk.Treeview(frame,columns=cols,show='headings',height=5)
            for c,w in zip(cols,([100,75,85,70,70,95,650] if name=='チップ情報' else [90,160,170,65,650])):tree.heading(c,text=c);tree.column(c,width=w,minwidth=50,stretch=c==cols[-1])
            scroll=ttk.Scrollbar(frame,command=tree.yview);scroll.pack(side='right',fill='y');tree.configure(yscrollcommand=scroll.set);tree.pack(fill='both',expand=True);tree.bind('<<TreeviewSelect>>',lambda e,n=name:self.select_record(n));self.tables[name]=tree
            for k,color in COLORS.items():tree.tag_configure(k,foreground=color)
        batch_frame=ttk.Frame(lower);lower.add(batch_frame,text='一括検査結果');self.batch_frame=batch_frame
        cols=('プログラム','判定','エラー','警告','注意','要確認','移動区間')
        self.batch_table=ttk.Treeview(batch_frame,columns=cols,show='headings',height=5)
        for c,w in zip(cols,(230,240,90,90,90,90,100)):
            self.batch_table.heading(c,text=c);self.batch_table.column(c,width=w,minwidth=60,stretch=c in ('プログラム','判定'))
        scroll=ttk.Scrollbar(batch_frame,command=self.batch_table.yview);scroll.pack(side='right',fill='y');self.batch_table.configure(yscrollcommand=scroll.set);self.batch_table.pack(fill='both',expand=True)
        self.batch_table.bind('<<TreeviewSelect>>',self.select_batch)
        for key,color in COLORS.items():self.batch_table.tag_configure(key,foreground=color)
        self.detail=ScrolledText(root,height=3,wrap='word',font=('Yu Gothic UI',10),bg='#1b2533',fg='#e6eef7');self.detail.pack(side='bottom',fill='x',padx=8,pady=3,before=self.split);self.detail.configure(state='disabled')
        ttk.Label(root,text='チップは宣言寸法に基づく推定モデル。NC検査結果は実機の安全性や加工許可を保証しません。 '+VERSION,padding=(10,3)).pack(side='bottom',fill='x',before=self.detail)
        self.build_settings()
        for variable in [self.inspection_mode,self.main,self.layer,self.units,self.nc_mm,self.diameter,self.rapid,self.zoff,self.roff,self.flipz,self.flipr]:variable.trace_add('write',lambda *_:self.changed())
        self.confirmed.trace_add('write',lambda *_:self.changed(reset_confirmation=False))
        if self.settings_warning:self.status.set(self.settings_warning)
        root.protocol('WM_DELETE_WINDOW',self.close);root.after(100,self.poll)

    def build_settings(self):
        for text,var,values in [('メインNC',self.main,[]),('DXFレイヤー',self.layer,['*']),('DXF単位',self.units,['ヘッダ指定','mm','inch']),('G00経路',self.rapid,['未確認（矩形警告）','直線（実機確認済）'])]:
            f=ttk.Frame(self.settings);f.pack(side='left',padx=5);ttk.Label(f,text=text).pack(anchor='w');combo=ttk.Combobox(f,textvariable=var,values=values,state='readonly',width=22);combo.pack()
            if text=='メインNC':self.main_combo=combo
            if text=='DXFレイヤー':self.layer_combo=combo
        for text,var in [('Z原点加算 mm',self.zoff),('半径原点加算 mm',self.roff)]:
            f=ttk.Frame(self.settings);f.pack(side='left',padx=5);ttk.Label(f,text=text).pack();ttk.Entry(f,textvariable=var,width=9).pack()
        options=ttk.Frame(self.root,padding=(10,2));options.pack(fill='x',before=self.split)
        ttk.Checkbutton(options,text='NC省略単位はmm（実機確認済）',variable=self.nc_mm).pack(side='left')
        ttk.Checkbutton(options,text='NCのXは直径指定',variable=self.diameter).pack(side='left');ttk.Checkbutton(options,text='DXF Z反転',variable=self.flipz).pack(side='left');ttk.Checkbutton(options,text='DXF 半径反転',variable=self.flipr).pack(side='left')
        checks=ttk.Frame(self.root,padding=(10,2));checks.pack(fill='x',before=self.split)
        ttk.Checkbutton(checks,text='原点・単位・保持領域とチップモデルを確認',variable=self.confirmed).pack(side='left',padx=8)

        moderow=ttk.Frame(self.root,padding=(10,2));moderow.pack(fill='x',before=self.split)
        ttk.Label(moderow,text='検査モード').pack(side='left')
        self.mode_combo=ttk.Combobox(moderow,textvariable=self.inspection_mode,values=['勾配＋DXF干渉（同時）','DXF・工具干渉','G01勾配（NCのみ）'],state='readonly',width=22);self.mode_combo.pack(side='left',padx=6)
        self.threshold_button=ttk.Button(moderow,text='検査条件を変更',command=self.edit_thresholds);self.threshold_button.pack(side='left',padx=4)
        ttk.Label(moderow,textvariable=self.threshold_summary,wraplength=650).pack(side='left')

    def edit_thresholds(self):
        if self.busy:self.status.set('解析が終了してから検査条件を変更してください');return
        if self.threshold_dialog is not None and self.threshold_dialog.winfo_exists():
            self.threshold_dialog.lift();return
        window=tk.Toplevel(self.root);self.threshold_dialog=window
        window.title('検査条件');window.transient(self.root);window.resizable(False,False)
        frame=ttk.Frame(window,padding=16);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='勾配・干渉の検査条件',font=('Yu Gothic UI',13,'bold')).grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,10))
        self.threshold_vars={};self.threshold_entries={}
        for i,(key,label) in enumerate([('angle_min','勾配の除外角度 下限（度）'),('angle_max','勾配の除外角度 上限（度）'),('height_limit','勾配の高低差 除外値（mm）'),('intrusion_allowance','干渉の食い込み 許容値（mm）')],1):
            var=tk.StringVar(value=number(getattr(self.thresholds,key)));self.threshold_vars[key]=var
            ttk.Label(frame,text=label).grid(row=i,column=0,sticky='w',padx=(0,20),pady=5)
            entry=ttk.Entry(frame,textvariable=var,width=16);entry.grid(row=i,column=1,sticky='ew',pady=5);self.threshold_entries[key]=entry
        ttk.Label(frame,text='角度：0～90度、下限≦上限。両端を含めて除外。\n高低差：min(|ΔX半径|, |ΔZ|)。寸法は実寸mm。\n保存後は「検証する」または「一括検査」で再検査。\n保存した条件は次回起動時にも引き継ぎます。',wraplength=530).grid(row=5,column=0,columnspan=2,sticky='w',pady=12)
        buttons=ttk.Frame(frame);buttons.grid(row=6,column=0,columnspan=2,sticky='e')
        ttk.Button(buttons,text='初期値を入力',command=lambda:[self.threshold_vars[k].set(number(v)) for k,v in asdict(Thresholds()).items()]).pack(side='left',padx=4)
        ttk.Button(buttons,text='キャンセル',command=window.destroy).pack(side='left',padx=4)
        ttk.Button(buttons,text='保存して適用',command=self.apply_thresholds).pack(side='left',padx=4)
        window.protocol('WM_DELETE_WINDOW',window.destroy);window.grab_set();self.threshold_entries['angle_min'].focus_set()

    def apply_thresholds(self):
        if self.busy:return
        try:
            values=Thresholds(**{k: (None if k in ('angle_min','angle_max') and not v.get().strip() else float(v.get())) for k,v in self.threshold_vars.items()}).validate()
        except ValueError as e:
            messagebox.showerror('検査条件',str(e) if str(e) and 'could not convert' not in str(e) else 'すべての欄に有効な数値を入力してください',parent=self.threshold_dialog);return
        try:save_thresholds(self.threshold_path,values)
        except OSError as e:
            messagebox.showerror('検査条件を保存できません',f'変更は適用していません。\n{e}',parent=self.threshold_dialog);return
        changed=values!=self.thresholds;self.thresholds=values;self.threshold_summary.set(values.label())
        if changed:self.changed(reset_confirmation=False)
        self.threshold_dialog.destroy();self.threshold_dialog=None
        self.status.set('検査条件を保存しました。再検査してください。' if changed else '検査条件を保存しました。')

    def toggle_settings(self):
        self.settings_open=not self.settings_open
        if self.settings_open:self.settings.pack(fill='x',before=self.split)
        else:self.settings.pack_forget()

    def changed(self,reset_confirmation=True):
        if self.restoring:return
        self._pick_program=None;self._trajectory_index=None;self._last_pick=None
        self.batch_results={};self.batch_table.delete(*self.batch_table.get_children())
        self.dirty=True;self.pause();self.cancel.set()
        if reset_confirmation and self.confirmed.get():self.confirmed.set(False)
        self.summary.set('設定/入力変更後：再検証が必要。前の結果は参考表示のみ')

    def labels(self):self.filelabels.set(f'NC {len(self.files)}本 / DXF {Path(self.dxf).name if self.dxf else "未選択"}')

    def open_nc(self):
        if self.busy:return
        paths=filedialog.askopenfilenames(title='メインNCと必要なサブを一緒に選択',filetypes=[('NC','*.MIN *.nc *.txt *.tap'),('すべて','*')])
        if not paths:return
        try:
            if len({Path(p).name for p in paths})!=len(paths):raise ValueError('同名NCは区別できません。ファイル名を整理して選択してください')
            self.files={Path(p).name:decode(p) for p in paths};self.main_combo['values']=list(self.files);self.source_combo['values']=list(self.files);self.main.set(next(iter(self.files)));self.source_name.set(self.main.get());self.show_source();self.labels();self.changed()
        except Exception as e:messagebox.showerror('読込エラー',str(e))

    def open_dxf(self):
        if self.busy:return
        path=filedialog.askopenfilename(title='旋削断面DXF（横Z・縦半径）',filetypes=[('DXF','*.dxf')])
        if path:self.dxf=path;self.layer.set('*');self.labels();self.changed();self.status.set('DXFを選択しました。③検証で輪郭を表示し、保持領域を確認してください。')

    def sample(self):
        if self.busy:
            return
        examples = APP_DIR/'examples'
        nc_path = examples/'synthetic-turn.nc'
        self.files = {nc_path.name: decode(nc_path)}
        self.dxf = str(examples/'synthetic-profile.dxf')
        self.main_combo['values'] = list(self.files)
        self.source_combo['values'] = list(self.files)
        self.main.set(nc_path.name)
        self.source_name.set(nc_path.name)
        self.units.set('mm')
        self.layer.set('*')
        self.zoff.set('0')
        self.roff.set('0')
        self.flipz.set(False)
        self.flipr.set(False)
        self.diameter.set(True)
        self.nc_mm.set(False)
        self.rapid.set('未確認（矩形警告）')
        self.inspection_mode.set('勾配＋DXF干渉（同時）')
        self.labels()
        self.show_source()
        self.changed()
        self.analyze()

    def analyze(self,batch=False):
        if self.busy:return
        mode='slope' if self.inspection_mode.get().startswith('G01勾配') else 'combined' if self.inspection_mode.get().startswith('勾配＋') else 'dxf'
        if not self.files or (mode!='slope' and not self.dxf):messagebox.showinfo('入力','勾配検査はNC、DXF・工具干渉はNCとDXFを選んでください');return
        try:
            z,r=float(self.zoff.get()),float(self.roff.get())
            if not all(math.isfinite(v) for v in (z,r)):raise ValueError()
        except ValueError:messagebox.showerror('入力','原点加算に有限値を入力してください');return
        thresholds=self.thresholds
        self.pause();self.cancel.clear();self.busy=True;self.check.configure(state='disabled');self.batch_check.configure(state='disabled');self.batch_results={};self.batch_table.delete(*self.batch_table.get_children());self.status.set('端末内で解析しています…');files=dict(self.files);main=self.main.get();dxf=self.dxf;layer=self.layer.get();units=self.units.get();nc_mm=self.nc_mm.get();diameter=self.diameter.get();confirmed=self.confirmed.get();rapid='linear' if self.rapid.get().startswith('直線') else 'unknown';flipz=self.flipz.get();flipr=self.flipr.get()
        def work():
            try:
                if mode=='slope':
                    drawing=Drawing(region=GeometryCollection(),boundary=GeometryCollection())
                else:
                    import ezdxf
                    if units=='ヘッダ指定':
                        code=ezdxf.readfile(dxf).header.get('$INSUNITS',0)
                        if code not in (1,4):raise ValueError('DXF単位がmm/inchとして確定できません。位置合わせ・設定で単位を指定してください')
                        scale=25.4 if code==1 else 1.
                    else:scale=25.4 if units=='inch' else 1.
                    drawing=load_dxf(dxf,layer,scale,z,r,flipz,flipr)
                manifest=dict(nc_decoded_text_sha256={n:hashlib.sha256(t.encode('utf-8')).hexdigest() for n,t in files.items()},dxf_bytes_sha256=hashlib.sha256(Path(dxf).read_bytes()).hexdigest() if mode!='slope' else None,settings=dict(inspection_mode=mode,slope_height_limit_mm=thresholds.height_limit,slope_height_basis='min(abs(delta_Z),abs(delta_X_radius))',slope_excluded_angle_range_degrees=[thresholds.angle_min,thresholds.angle_max],intrusion_allowance_mm=thresholds.intrusion_allowance,chip_shape_rule="declared_signed_spans_v1",diameter=diameter,nc_initial_mm_confirmed=nc_mm,layer=layer,units=units,z_offset=z,r_offset=r,flip_z=flipz,flip_r=flipr,confirmed=confirmed,rapid=rapid),version=VERSION)
                options=dict(diameter=diameter,initial_mm=nc_mm)
                if batch:
                    results=inspect_all(files,drawing,manifest,options,confirmed,rapid,mode=mode,intrusion_allowance=thresholds.intrusion_allowance,slope_options=thresholds.slope_options(),cancel=self.cancel.is_set,progress=lambda message:self.jobs.put(('progress',message)))
                    self.jobs.put(('batch_done',results))
                else:
                    program=parse(files,main,**options)
                    records,matches=inspect_program(program,drawing,confirmed,rapid,mode=mode,intrusion_allowance=thresholds.intrusion_allowance,slope_options=thresholds.slope_options(),cancel=self.cancel.is_set,progress=lambda n:self.jobs.put(('progress',f'比較中：{n}区間')) if n%100==0 else None)
                    if self.cancel.is_set():raise InterruptedError('入力変更または中止。結果は採用しません')
                    self.jobs.put(('done',(program,drawing,records,matches,{**manifest,'main':main})))
            except Exception as e:self.jobs.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()

    def poll(self):
        if self.closing:return
        for _ in range(300):
            try:kind,data=self.jobs.get_nowait()
            except queue.Empty:break
            if kind=='progress':self.status.set(str(data))
            elif kind=='error':self.busy=False;self.check.configure(state='normal');self.batch_check.configure(state='normal');self.dirty=True;self.status.set('未完了：'+data)
            elif kind in ('done','batch_done'):
                self.busy=False;self.check.configure(state='normal');self.batch_check.configure(state='normal')
                if self.cancel.is_set():self.dirty=True;self.status.set('入力変更または中止。結果は採用しません');continue
                self.dirty=False
                if kind=='done':self.apply_result(data)
                else:
                    self.batch_results=data
                    for i,(name,result) in enumerate(data.items()):
                        row=result_summary(name,result);tag='エラー' if row['error'] else '警告' if row['warning'] else '注意' if row['caution'] else '要確認' if row['unknown'] or isinstance(result,str) else '一致'
                        self.batch_table.insert('','end',iid=str(i),values=tuple(row[k] for k in ('name','state','error','warning','caution','unknown','segments')),tags=(tag,))
                    first=next((r for r in data.values() if not isinstance(r,str)),None)
                    if first is not None:self.apply_result(first)
                    else:self.dirty=True;self.summary.set('検査失敗のみ。表示中の軌跡は前の結果です')
                    self.tabs.select(self.batch_frame);bad=sum(isinstance(r,str) for r in data.values());flagged=sum(result_summary(n,r)['error']>0 or result_summary(n,r)['warning']>0 for n,r in data.items())
                    self.status.set(f'一括検査 {len(data)}本：エラー・警告あり {flagged}本／検査失敗 {bad}本。各行を選択して詳細表示。要確認は一覧の件数を確認してください。')
        self.root.after(80,self.poll)

    def apply_result(self,data):
        self._pick_program=None;self._trajectory_index=None;self._last_pick=None
        self.pause();self.program,self.drawing,self.records,self.matches,self.manifest=data
        self.restoring=True
        try:self.main.set(self.manifest.get('main',self.main.get()))
        finally:self.restoring=False
        self.source_name.set(self.main.get());self.show_source();self.context.set(f'{self.main.get()} ／ 検証可能な移動区間なし');self.point.set('Z — / X —')
        self.current=0;self.layer_combo['values']=['*',*self.drawing.layers];self.populate();self.fit();self.select_segment(0)
        self.status.set('勾配検査終了。DXF干渉は今回検査していません。未解釈箇所は要確認を参照。' if self.manifest.get('settings',{}).get('inspection_mode')=='slope' else '勾配＋DXF干渉の同時検査終了。未確認項目は指摘一覧へ。元NCと照合してください。' if self.manifest.get('settings',{}).get('inspection_mode')=='combined' else '解析終了。未確認項目は指摘一覧へ。元NCと照合してください。')
        counts={s:sum(r.severity==s for r in self.records) for s in COLORS}
        self.summary.set(('G01勾配検査（DXF干渉は対象外） ／ ' if self.manifest.get('settings',{}).get('inspection_mode')=='slope' else '勾配＋DXF干渉 同時検査 ／ ' if self.manifest.get('settings',{}).get('inspection_mode')=='combined' else '')+''+f'エラー {counts["エラー"]} / 警告 {counts["警告"]} / 注意 {counts["注意"]} / 要確認 {counts["要確認"]} ／ 一致/接触候補 {len(self.matches)}行 ／ {len(self.program.segments)}移動区間（ホルダー未検証）')

    def select_batch(self,event=None):
        selected=self.batch_table.selection()
        if self.busy or not selected:return
        name=self.batch_table.item(selected[0],'values')[0];result=self.batch_results.get(name)
        if result is None:return
        if isinstance(result,str):self.status.set(f'{name}：検査失敗：{result}');return
        self.apply_result(result);self.status.set(f'一括検査結果：{name}。指摘行タブで詳細を確認できます。')

    def populate(self):
        self.row_records={}
        for name,data in [('指摘行',self.records),('DXF一致行',self.matches)]:
            tree=self.tables[name];tree.delete(*tree.get_children())
            for i,r in enumerate(data):
                iid=str(i);tree.insert('', 'end',iid=iid,values=(r.severity,r.kind,r.source,r.line,r.message),tags=(r.severity,));self.row_records[name,iid]=r
        tree=self.tables['チップ情報'];tree.delete(*tree.get_children())
        for tool in self.program.tools:
            tree.insert('', 'end',values=(
                tool.code, tool.r, tool.z_span, tool.radial_span, tool.width_axis,
                '宣言あり' if tool.valid() else '未判定', json.dumps(tool.evidence,ensure_ascii=False),
            ))

    def select_record(self,name):
        selection=self.tables[name].selection()
        if not selection or (name,selection[0]) not in self.row_records:return
        record=self.row_records[name,selection[0]];self.pause()
        if record.segment>=0:self.select_segment(record.segment)
        else:self.source_name.set(record.source);self.show_source(record.line)
        self.detail.configure(state='normal');self.detail.delete('1.0','end');self.detail.insert('end',f'{record.severity} / {record.kind}\n{record.message}\n{record.source} L{record.line}：{record.text}\n先行行：{record.previous or "—"}\n根拠：{record.basis}');self.detail.configure(state='disabled')

    def show_source(self,line=None):
        text=self.files.get(self.source_name.get(),'');self.nc.configure(state='normal');self.nc.delete('1.0','end');self.nc.insert('end','\n'.join(f'{i:5}  {r}' for i,r in enumerate(text.splitlines(),1)));self.nc.configure(state='disabled')
        if line and line>0:self.nc.tag_add('active',f'{line}.0',f'{line}.end');self.nc.see(f'{line}.0')

    def nc_click(self,event):
        if self.dirty or not self.program:return
        line=int(self.nc.index(f'@{event.x},{event.y}').split('.')[0]);matches=[i for i,s in enumerate(self.program.segments) if s.source==self.source_name.get() and s.line==line]
        if matches:self.pause();self.select_segment(matches[0]);self.status.set(f'元NC L{line}：実行候補{len(matches)}回。指摘行で呼出元も確認できます。')

    def select_segment(self,index,fraction=0.):
        if not self.program or not self.program.segments:return
        self.current=max(0,min(index,len(self.program.segments)-1));self.fraction=max(0.,min(1.,fraction));s=self.program.segments[self.current];self.source_name.set(s.source);self.show_source(s.line);self.context.set(f'{s.source} L{s.line} ／ {s.motion} ／ {s.tool.code} ／ INSERT R {s.tool.r} / Z {s.tool.z_span} / 半径 {s.tool.radial_span}');self.draw_cursor()

    def pick_trajectory(self,event):
        if self.busy or self.dirty or not self.program or not self.program.segments:
            self.status.set('軌跡を選択する前に最新の検証を完了してください。');return
        if self._pick_program is not self.program:
            self._trajectory_index=TrajectoryIndex(self.program.segments);self._pick_program=self.program;self._last_pick=None
        w,h=self.canvas.winfo_width(),self.canvas.winfo_height();origin=getattr(self,'origin',(0,0))
        point=((event.x-w/2-self.pan[0])/self.scale+origin[0],origin[1]-(event.y-h/2-self.pan[1])/self.scale)
        stride=max(1,math.ceil(len(self.program.segments)/3000))
        hits=self._trajectory_index.hits(point,8/self.scale,allowed=lambda i:i%stride==0 or i==self.current)
        if not hits:self._last_pick=None;self.status.set('クリック付近に選択できる軌跡がありません。線に近づけるか拡大してください。');return
        view=(id(self.program),self.scale,tuple(self.pan),origin,w,h)
        indices=tuple(hit.segment for hit in hits)
        choice=next((i for i,h in enumerate(hits) if h.segment==self.current and abs(h.distance-hits[0].distance)*self.scale<=1e-6),0)
        if self._last_pick:
            px,py,oldview,oldindices,oldchoice=self._last_pick
            if view==oldview and indices==oldindices and math.hypot(event.x-px,event.y-py)<=4:choice=(oldchoice+1)%len(hits)
        hit=hits[choice];self._last_pick=(event.x,event.y,view,indices,choice)
        self.pause();self.select_segment(hit.segment,hit.fraction);self.draw();s=self.program.segments[hit.segment];p=hit.point
        x=p[1]*(2 if self.diameter.get() else 1)
        lines=[f'軌跡選択：{s.source} L{s.line} / {s.motion} / 実行区間 {hit.segment+1} / 候補 {choice+1}/{len(hits)}',
               f'選択位置（補間計算値）：Z {p[0]:+.6f} / X {x:+.6f} mm（物理半径 {p[1]:+.6f}）',
               f'工具 {s.tool.code} / R {s.tool.r} / Z寸法 {s.tool.z_span} / 半径方向寸法 {s.tool.radial_span} / 幅軸 {s.tool.width_axis}',
               f'元NC：{s.text}',f'呼出元：{s.trace or "メイン"} / 工具根拠：{s.tool.evidence}']
        if s.tool.valid():
            dz,dr=s.tool.offset();lines.insert(3,f'ノーズ円中心（計算値）：Z {p[0]+dz:+.6f} / 物理半径 {p[1]+dr:+.6f} mm')
        else:lines.insert(3,'チップ情報が未確定のため形状表示不可。')
        if s.motion=='G00':lines.append('G00は描画直線上の参考位置。実機経路は未確認の場合があります。')
        elif s.error:lines.append(f'円弧の描画弦誤差≤{s.error:.9g}mm。表示線上の補間位置です。')
        self.detail.configure(state='normal');self.detail.delete('1.0','end');self.detail.insert('end','\n'.join(lines));self.detail.configure(state='disabled')
        self.status.set(f'軌跡選択：{s.source} L{s.line} / 候補 {choice+1}/{len(hits)}。'+('同じ位置を再クリックすると次の候補へ。' if len(hits)>1 else '選択位置の刃先形状と元NCを表示しています。'))

    def fit(self):
        bounds=[]
        if self.drawing and not self.drawing.boundary.is_empty:bounds.append(self.drawing.boundary.bounds)
        if self.program:
            for s in self.program.segments:
                zs=[p[0] for p in s.points];rs=[p[1] for p in s.points];bounds.append((min(zs),min(rs),max(zs),max(rs)))
        if not bounds:return
        lowz=min(b[0] for b in bounds);lowr=min(b[1] for b in bounds);highz=max(b[2] for b in bounds);highr=max(b[3] for b in bounds);w=max(100,self.canvas.winfo_width());h=max(100,self.canvas.winfo_height());self.scale=min((w-80)/max(highz-lowz,1),(h-80)/max(highr-lowr,1));self.origin=((lowz+highz)/2,(lowr+highr)/2);self.pan=[0,0];self.draw()

    def xy(self,p):
        origin=getattr(self,'origin',(0,0));return ((p[0]-origin[0])*self.scale+self.canvas.winfo_width()/2+self.pan[0],self.canvas.winfo_height()/2-(p[1]-origin[1])*self.scale+self.pan[1])

    def draw(self):
        self.canvas.delete('all')
        if self.drawing:
            polygons=list(self.drawing.region.geoms) if self.drawing.region.geom_type=='MultiPolygon' else [self.drawing.region]
            for p in polygons:
                if p.is_empty or p.geom_type!='Polygon':continue
                self.canvas.create_polygon(*[v for pt in p.exterior.coords for v in self.xy(pt)],fill='#243f52',outline='')
                for hole in p.interiors:self.canvas.create_polygon(*[v for pt in hole.coords for v in self.xy(pt)],fill='#17212d',outline='')
            for edge in self.drawing.edges:self.canvas.create_line(*[v for pt in edge.coords for v in self.xy(pt)],fill='#dbe6f2',width=2)
        if self.program:
            slope_indices={r.segment for r in self.records if r.kind=='G01勾配'}
            stride=max(1,math.ceil(len(self.program.segments)/3000))
            for i,s in enumerate(self.program.segments):
                if i%stride and i!=self.current:continue
                coords=[v for pt in s.points for v in self.xy(pt)];self.canvas.create_line(*coords,fill='#ffbd69' if i in slope_indices else '#8292a8' if s.motion=='G00' else '#83d487',dash=(5,4) if s.motion=='G00' else (),width=1)
            if stride>1:self.canvas.create_text(12,12,anchor='nw',fill='#ffd38d',text='表示のみ間引き。判定は全区間を処理。')
        self.canvas.create_text(10,self.canvas.winfo_height()-10,anchor='sw',fill='#b9cddd',text='左クリック：軌跡位置を選択　左ドラッグ：矩形で拡大／縮小　右ドラッグ：移動　ホイール：拡大縮小　右=Z＋／上=X＋')
        self.draw_cursor()

    def draw_cursor(self):
        self.canvas.delete('cursor')
        if not self.program or not self.program.segments:return
        s=self.program.segments[self.current];pos=self.fraction*(len(s.points)-1);index=min(int(pos),len(s.points)-2);t=pos-index;p=tuple(s.points[index][a]*(1-t)+s.points[index+1][a]*t for a in (0,1));x,y=self.xy(p);self.canvas.create_oval(x-4,y-4,x+4,y+4,fill='#ffba69',outline='',tags='cursor');self.point.set(f'描画位置（計算値） Z {p[0]:+.6f} mm / X {p[1]*(2 if self.diameter.get() else 1):+.6f} mm　行順再生（実加工時間とは別）')
        self.canvas.create_line(*[v for pt in s.points for v in self.xy(pt)],fill='#ffa84c',width=3,tags='cursor')
        if s.tool.valid():
            dz,dr=s.tool.offset();cx,cy=self.xy((p[0]+dz,p[1]+dr))
            self.canvas.create_line(x,y,cx,cy,fill='#cca5ff',dash=(3,2),tags='cursor')
            self.canvas.create_oval(cx-3,cy-3,cx+3,cy+3,fill='#cca5ff',outline='',tags='cursor')
            self.canvas.create_text(10,10,anchor='nw',fill='#cca5ff',text=f'橙：NC仮想刃先／紫：ノーズ円中心　中心−指令点 ΔZ={dz:+g} / Δr={dr:+g} mm',tags='cursor')
            inner,_=chip_sweep(s,at=p)
            if inner.geom_type=='Polygon':self.canvas.create_polygon(*[v for pt in inner.exterior.coords for v in self.xy(pt)],outline='#cca5ff',fill='',width=2,tags='cursor')
            elif hasattr(inner,'coords'):
                pts=list(inner.coords)
                if len(pts)>1:self.canvas.create_line(*[v for pt in pts for v in self.xy(pt)],fill='#cca5ff',width=2,tags='cursor')

    def zoom_at(self,factor,x,y,scale=None,pan=None):
        base=self.scale if scale is None else scale
        oldpan=list(self.pan if pan is None else pan)
        target=max(1e-6,min(1e6,base*factor));ratio=target/base
        cx=self.canvas.winfo_width()/2;cy=self.canvas.winfo_height()/2
        self.pan=[x-cx-(x-cx-oldpan[0])*ratio,y-cy-(y-cy-oldpan[1])*ratio]
        self.scale=target;self.draw()
    def zoom(self,e):self.zoom_at(1.2 if e.delta>0 else 1/1.2,e.x,e.y)
    def zoom_start(self,e):
        self.pause();self.zoom_gesture_distance=0.;self.zoom_anchor=(e.x,e.y,self.scale,list(self.pan))
    def zoom_drag(self,e):
        if not hasattr(self,'zoom_anchor'):return
        x,y,_,_=self.zoom_anchor;self.canvas.delete('zoom_box')
        self.zoom_gesture_distance=max(self.zoom_gesture_distance,math.hypot(e.x-x,e.y-y))
        if self.zoom_gesture_distance<=4:return
        self.canvas.create_rectangle(x,y,e.x,e.y,outline='#6cd5ff',dash=(5,3),width=2,tags='zoom_box')
    def zoom_end(self,e):
        if not hasattr(self,'zoom_anchor'):return
        x,y,scale,pan=self.zoom_anchor;del self.zoom_anchor;self.canvas.delete('zoom_box')
        if max(getattr(self,'zoom_gesture_distance',0),math.hypot(e.x-x,e.y-y))<=4:
            self.pick_trajectory(e);return
        w=self.canvas.winfo_width();h=self.canvas.winfo_height()
        x=max(0,min(w,x));y=max(0,min(h,y));ex=max(0,min(w,e.x));ey=max(0,min(h,e.y))
        bw=abs(ex-x);bh=abs(ey-y)
        if min(bw,bh)<8:return
        factor=min(w/bw,h/bh);cx=(x+ex)/2;cy=(y+ey)/2
        if ex<x and ey<y:
            factor=1/factor;newpan=[cx-w/2+pan[0]*factor,cy-h/2+pan[1]*factor]
        else:newpan=[(w/2-cx+pan[0])*factor,(h/2-cy+pan[1])*factor]
        target=scale*factor
        if not 1e-6<=target<=1e6:self.status.set('倍率の上限/下限です。範囲を広げて指定してください。');return
        self.scale=target;self.pan=newpan;self.draw()
    def drag_move(self,e):
        if hasattr(self,'drag'):self.pan[0]+=e.x-self.drag[0];self.pan[1]+=e.y-self.drag[1];self.drag=(e.x,e.y);self.draw()
    def pause(self):
        self.playing=False
        if self.job:
            self.root.after_cancel(self.job);self.job=None
    def play(self):
        if self.dirty or not self.program or not self.program.segments:self.status.set('検証を完了してから再生してください');return
        if self.playing:return
        self.playing=True;self.tick()
    def tick(self):
        if not self.playing:return
        self.fraction+=.035*self.speed.get()
        if self.fraction>=1:
            if self.current+1>=len(self.program.segments):self.fraction=1.;self.draw_cursor();self.pause();return
            self.select_segment(self.current+1)
        self.draw_cursor();self.job=self.root.after(40,self.tick)
    def step(self,delta):self.pause();self.select_segment(self.current+delta)
    def next_issue(self):
        self.pause();indices=sorted({r.segment for r in self.records if r.segment>=0})
        if indices:self.select_segment(next((i for i in indices if i>self.current),indices[0]))

    def export(self):
        if self.dirty or self.busy or not self.program:messagebox.showinfo('保存','最新の検証を完了してから保存してください');return
        path=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('全根拠JSON','*.json'),('指摘と一致CSV','*.csv')],initialfile='lathe-inspection.json')
        if not path:return
        data=dict(batch_summary=[result_summary(n,r) for n,r in self.batch_results.items()],manifest=self.manifest,notice='NC指令点と宣言寸法に基づくチップ推定包絡。実機の安全性や加工許可を保証しません。',records=[asdict(r) for r in self.records],matches=[asdict(r) for r in self.matches],tools=[asdict(t) for t in self.program.tools],executions=[dict(source=s.source,line=s.line,trace=s.trace,tool=asdict(s.tool)) for s in self.program.segments])
        try:
            if path.lower().endswith('.csv'):
                with open(path,'w',encoding='utf-8-sig',newline='') as f:
                    fields=list(asdict(self.records[0] if self.records else self.matches[0]).keys()) if self.records or self.matches else ['severity','message'];writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows({key: csv_cell(value) for key,value in row.items()} for row in data['records']+data['matches'])
            else:Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
            self.status.set('保存しました：'+path)
        except OSError as e:messagebox.showerror('保存',str(e))

    def help(self):
        messagebox.showinfo(
            '使い方・判定範囲',
            '架空データは「サンプル」で開けます。NC一式とDXFを選び、単位と原点を確認します。\n'
            'DXFは横がZ、縦がXの実半径です。保持側とチップのモデルを確認してから再検証します。\n'
            'チップはT指令に付ける公開形式のINSERT宣言で指定します。詳細はREADME.ja.mdを参照してください。\n'
            '未知の制御や単位不明の区間は要確認です。検査結果は実機の安全性や加工許可を保証しません。',
        )

    def close(self):self.closing=True;self.cancel.set();self.pause();self.root.destroy()

def csv_cell(value):
    """Keep exported NC text and file names as literal spreadsheet text."""
    if isinstance(value, str) and (value.startswith(('\t', '\r', '\n')) or value.lstrip().startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠'))):
        return "'" + value
    return value


def main():
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument('--sample', action='store_true', help='Open the synthetic example')
    options = parser.parse_args()
    try:
        root = tk.Tk()
    except tk.TclError as error:
        parser.exit(1, f'Tk initialization failed. Verify Python/Tk or set TCL_LIBRARY and TK_LIBRARY to a compatible runtime.\n{error}\n')
    app = App(root)
    if options.sample:
        root.after_idle(app.sample)
    root.mainloop()


if __name__ == '__main__':
    main()
