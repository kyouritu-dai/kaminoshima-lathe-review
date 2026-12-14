# Kaminoshima Lathe Review

[English](README.md)

2軸旋削のNCとDXF断面をWindows上で照合するソース版です。検査項目から元の指令行と軌跡を確認できます。開発元は、長崎市神ノ島の有限会社協立鉄工所です。

## 起動

WindowsのPython 3.14とTkが必要です。このフォルダでPowerShellを開きます。

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py --sample
```

`--sample` を省くとファイル未選択で起動します。依存の取得にはネット接続が必要です。NCとDXFを使う処理は端末内で実行します。利用者が保存した検査条件は、Windowsでは `%LOCALAPPDATA%/LatheInspectorCandidate/inspection-settings.json` に格納します。最初は勾配の除外角度なし、高低差と食い込み許容は0 mmです。

Tkの初期化に失敗する場合は、同じPythonで `python -m tkinter` を確認してください。互換性がある別のTcl/Tkランタイムを使う場合は、その `tcl8.6` と `tk8.6` の場所を `TCL_LIBRARY` と `TK_LIBRARY` に指定します。

## 架空例の見方

1. 「サンプル」で架空NCと架空DXFを開き、輪郭の保持側と座標を確認します。DXFの横軸はZ、縦軸はXの実半径です。例題のNCはX直径指定です。
2. 「原点・単位・保持領域とチップモデルを確認」を選び、「検証する」を押します。指摘欄で8行目の指令点とチップ包絡の進入を確認できます。
3. 指摘を選択すると元NC行と軌跡が連動します。JSONとCSVには元の指令行などが入るので、共有には架空例を使ってください。

チップ包絡を使う場合は、工具を選ぶ `T` 指令のコメントに完全な宣言を置きます。`INSERT_R` は丸め半径、`INSERT_Z` と `INSERT_RADIAL` は指令点から見た各方向の符号付き寸法（実寸mm）、`INSERT_WIDTH_AXIS` は切刃側の2角を丸める幅軸（`X` または `Z`）です。サンプルでは `INSERT_R=0.4 INSERT_Z=2 INSERT_RADIAL=3 INSERT_WIDTH_AXIS=X` を使っています。工具寸法はNCのX径指定でも半分にしません。形状が未宣言・不完全・不正なら、チップ包絡は要確認になります。

## 解釈範囲

FANUC系の一部を想定。G00/G01/G02/G03、G18、G21、G40、X/Z/U/W、I/KまたはR円弧と、定数M98 P/L・M99を扱います。M00/01/03/04/05/08/09は移動を伴わない指令として扱い、M02/30は終了です。`M3.0` は整数値として扱い、`M3.9` や `M30.0000000000000000000001` はその出典行で実行展開を停止します。サブ内の停止は呼出元も含めて記録します。

G20、固定サイクル、変数マクロ、刃先補正やメーカー固有の補助機能は範囲外です。未対応の制御は要確認になります。DXFは閉じた確認済み領域でのみ削り込みを判定し、開いた輪郭は接触候補まで表示します。G00の実経路が未確認なら保守的な移動範囲を使います。実機のホルダー、チャック、材料除去、機械補正は検査範囲外です。

**NC検査結果は実機の安全性や加工許可を保証しません。サンプルを機械へ送らないでください。**

## ライセンス

本プロジェクトのソースコードは [MITライセンス](LICENSE) で公開しています。第三者ライブラリには各ライブラリの条件が適用されます。[第三者依存のライセンス一覧](THIRD_PARTY_NOTICES.md)

## 回帰試験

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:LATHE_CANDIDATE_TEST_GUI = '1'
.\.venv\Scripts\python.exe -m pytest -q
```

GUI試験はTkの画面利用が可能な環境で有効にします。それ以外の試験はこの環境変数なしで実行できます。
