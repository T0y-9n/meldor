# Meldor 0.29.35

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64 and Linux x86_64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.29.35)

[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.29.35/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.29.35/meldor/AI.en.md)

## What's new in 0.29.35

In Geometry Nodes, Scale Elements now transforms each selected vertex once when the center and scale are constant. Use Uniform mode on faces or edges. If either input varies by element, the node still uses island averages.

The uv_sphere command now writes face offsets, vertex indices and UVs directly into their final arrays.

In the UV Editor, Merge at Center and Align X, Y and Auto now collect the coordinates needed for each operation while reading the selection.

## Changes in 0.29.34

Merge at Center and Align X, Y and Auto in the UV Editor now use the selection at the start of the operation. Shared UVs move together, and alignment averages use double precision.

## Changes in 0.29.33

UV sphere creation now computes the radius and height once per latitude and the direction once per longitude.

## Changes in 0.29.32

Modeling scripts and material baking now encode mesh and image data in blocks. Saved data and the transfer format are unchanged.

## Changes in 0.29.31

Grid creation now writes face offsets and corners directly into their final arrays, avoiding a temporary allocation per face.

## Changes in 0.29.30

On Windows, checking large meshes for manual edits is faster. Saved checksums remain unchanged.

## Changes in 0.29.29

Modeling scripts now apply flat and smooth shading in one pass. Large meshes also use bulk transfers for integer attributes.

## Changes in 0.29.28

When you apply a modeling script, Meldor now transfers mesh data in arrays. When you first update a saved script from an earlier version, Meldor checks both formats before replacing any parts.

## Changes in 0.29.27

Meldor reads Blender mesh attributes in bulk when checking for hand edits. Modeling scripts also apply face shading in one pass and transfer UV coordinates more efficiently. Saved recipes keep their existing part identifiers.

## Changes in 0.29.26

Modeling scripts now reuse checked mesh data from Rattle to identify unchanged parts. This avoids writing the same arrays as JSON a second time. When you update an older recipe, Meldor checks the saved geometry before upgrading its identifier.

## Changes in 0.29.25

Modeling scripts now count edge uses directly when reporting mesh properties. This reduces the time spent on repeated edits and checks. Meldor computes signed volume only for closed meshes with consistent face orientation.

## Changes in 0.29.24

The rotate command in modeling scripts now accepts large angles throughout its documented range. For example, rotate A z 6000 now gives the same orientation as rotate A z 240. The angle must be strictly between -36,000 and 36,000 degrees.

## Changes in 0.29.23

Meldor checks the geometry returned by modeling scripts with fewer repeated calls and avoids copying edge lists during validation. Malformed edge records now produce a modeling error before any edits are applied.

## Changes in 0.29.22

When a modeling script joins a painted part and a part without a material, the unpainted faces keep their default appearance in either order. Meldor reuses a matching default material slot when available. If joining parts or assigning a material would exceed 4,096 slots across the session, Meldor stops before changing either part.

## Changes in 0.29.21

Creating or updating an assembly now computes each part’s geometry and pose fingerprints once. Meldor uses those same values to identify changes and save the assembly. This also speeds up large grid recipes. The checks that protect hand edits and external references still apply.

## Changes in 0.29.20

When all faces are smooth, Meldor now calculates vertex and face-center angles in one batch for automatic UVs on curved parts with the `wide`, `narrow`, `panorama` or `armor` finish. Rattle determines the angular span and height range, as well as the number of texture repeats for `armor`. The same meshes qualify for this operation as before. This release also fixes a bug that could collapse the texture into a vertical line when the angular span was very small.

## Changes in 0.29.19

Meldor now calculates automatic UVs for curved scripted parts in one batch when every face is smooth and the finish is `wide`, `narrow`, `panorama` or `armor`. Each finish keeps its own texture scale and placement. Meldor uses the previous method in Edit Mode, for partial face selections, flat-shaded faces or explicit UVs, and when the mesh exceeds 4,194,304 vertices or 4,194,304 face corners.

## Changes in 0.29.18

When Meldor generates UVs for scripted parts, it keeps existing sharp edges. For an edge shared by two smooth faces, it now compares the dot product of the face normals with the cosine of 0.55 radians (about 31.5 degrees). Close to this threshold, rounding can change which edges are marked sharp compared with 0.29.17. Check the shading along shallow folds when you rebuild a part.

## Changes in 0.29.17

For scripted parts with automatic planar UVs, Rattle now reads shared vertices directly and identifies which edges need an angle check. Blender still measures those angles. Existing UV coordinates supplied by a script keep their corner order.

## Changes in 0.29.16

In the UV Editor, **Arrange/Align Islands** can now use Rattle on triangulated meshes where many faces meet at a vertex. One example is the cap of a cone with hundreds of sides.

In Edit Mode, select all faces of one mesh and all its UVs. With the pointer over the UV Editor, press **F3** and search for **Arrange/Align Islands**. Meldor uses the existing calculation for partial selections, marked seams between faces and tiny gaps between neighboring UVs.

### Edit a NURBS surface

Meldor now uses Rattle to recalculate NURBS surfaces as you edit them. This includes surfaces that wrap around a seam, such as the side of a bottle.

Select a NURBS surface, press **Tab** to enter Edit Mode and select a control point. Press **G** to move it. To change how strongly the point pulls on the surface, adjust its weight. The control points stay editable.

### Hook to New Object

With no vertices selected, **Hook to New Object** now places the new Empty at the center of the active vertex group. Previously, the Empty could appear far from the mesh.

### Smooth a terraced hillside

Meldor now uses Rattle for the **Smooth** modifier when the **Vertex Group** field is empty.

To soften the steps on a terrain mesh while keeping its outline in plan view, use **Alt+D** to make a linked copy and move it beside the original. Add **Smooth** to the copy. Leave only **Z** enabled, set **Repeat** to 24 and drag **Factor** from 0 to 1. The slopes on the copy soften while the original keeps its terraces.

### Weight Paint

Fixed a problem with **Weight Gradient** when **Auto Normalize** was on. Weights could change on unselected vertices or shift when you released the mouse button.

### Displace along surface normals

To thicken a ring, add a **Displace** modifier and choose **Normal**. Set **Midlevel** to 0.5 and **Strength** to 0.5. With no texture or vertex group, each vertex moves 0.25 units along its normal. The outside of the ring expands and the hole gets smaller.

Meldor now uses Rattle for **Normal** and **Custom Normal** when both the texture and vertex group are empty. Blender supplies the normal vectors, including any custom normals stored on the mesh.

### Axis offsets in the Displace modifier

To lift a panel above its frame without moving the object origin, add a **Displace** modifier and set **Direction** to **Z**. With **Midlevel** at 0.5 and **Strength** at 2, the mesh moves one unit along its local Z axis. Set **Strength** to −2 to move it the other way.

Meldor now uses Rattle for X, Y and Z offsets in both local and global space. Leave the texture and vertex group empty to use this calculation.

### Editing long NURBS curves

Moving a control point on a long NURBS curve now takes less time to recalculate. For splines with 128 or more control points, Meldor uses Rattle to look for the next curve segment starting where the previous sample ended.

To try it, select a long NURBS curve, enter Edit Mode with **Tab**, select a control point and press **G** to move it. The optimization runs automatically.

### Bend mode in Simple Deform

When bending a pipe, the vertices around a cross-section often turn through the same angle. Meldor now reuses that rotation in **Simple Deform → Bend**.

Select a mesh with several cuts along its length, add **Simple Deform**, and choose **Bend**. Adjust **Angle** and **Axis**. Leave **Origin** and **Vertex Group** empty to use the Rattle calculation. If you set either field, Meldor uses Blender’s existing calculation.

### AI Live and the Build modifier

Select an object in Object Mode, press **N** in the 3D Viewport and open **Meldor → AI Live**. Choose **Local**, type `scale x 2` and click **Preview**. Check the object name and choose **Apply**. The object doubles in size along its local X axis. Its Y and Z scales stay the same.

Chat actions start at **2×**. Pick a speed from **1× to 4×**, or press **↑** or **↓** in the same viewport while the object moves. Press **Esc** to cancel or **Ctrl+Z** to undo a completed action.

The Build modifier now uses Rattle to count the vertices, edges and faces to show at each frame. It also skips a temporary list when Randomize is off.

### Setting the origin of a mesh

If a part spins around a point far from the mesh, select it in Object Mode and choose **Object → Set Origin → Origin to Geometry**. Set **Center** to **Median Center** in the last operation panel. The orange dot moves to the average position of the vertices. The mesh stays in place.

Meldor now uses Rattle for this calculation on meshes with up to 1,024 vertices. Larger meshes keep Blender’s parallel calculation.

### Child Of constraints

Use **Set Inverse** in a **Child Of** constraint to keep a prop in place as you attach it to a moving target. For example, you can attach a cup to a hand without first moving the cup to the hand’s origin.

Meldor now uses Rattle to calculate the inverse for objects and pose bones. If the calculation fails its precision checks, Meldor uses Blender’s original calculation. The controls stay in the same place.

### Mesh and curve editing

In Edit Mode, select an edge shared by two faces. Choose **Mesh → Meldor Shape Edit → Rotate Edges**. Turn on **Counterclockwise** to rotate the other way. To improve a patch of triangles, select its faces and choose **Beautify Faces**. Lower **Angle Limit** to leave sharper folds alone.

Both tools create an edited copy. Other objects that share the original mesh keep their shape. By default, Meldor stops an edit that would increase the number of zero-area faces or edges where adjacent faces disagree about orientation.

Object parenting now uses a new inverse transform for ordinary cases and keeps the existing calculation for unstable transforms. This release also updates the calculations behind vector math and color blending in material nodes.

Curve deformation also checks for shapes where the result may differ from Blender. In those cases, Meldor directs you to the **Curve** modifier and leaves the mesh untouched.

### Simple Deform · Taper

To narrow one end of a cylinder, add a **Simple Deform** modifier and choose **Taper**. For a cylinder standing upright, select **Z** and drag **Factor**. Reverse the sign to narrow the other end. Lock **X** to change only the width along **Y**.

Leave **Origin** and **Vertex Group** empty to use parallel updates. If you specify either one, Meldor uses the previous calculation.

### Simple Deform · Stretch

Add a **Simple Deform** modifier, choose **Stretch** and pick an axis. Drag **Factor** to stretch or squash the mesh. To limit the stretch along that axis to the middle half, set **Limits** to 0.25 and 0.75. The ends move along the axis with the stretched section.

When you leave **Origin** and **Vertex Group** empty, Meldor now updates the vertices in parallel without making a second copy of their positions. Axis locks still work. Specifying an origin or vertex group keeps the previous calculation.

### Mask by vertex group

To isolate part of a mesh, add a **Mask** modifier, choose **Vertex Group** and select the group. Leave **Smooth** off. With **Threshold** set to 0.5, only vertices with weights above 0.5 remain visible. Click the double arrow to show the other side, including vertices at exactly 0.5.

Meldor now copies runs of adjacent vertices together when it builds the masked mesh. Smooth masks and masks driven by an armature follow the same path as before.

### Vertex Weight Edit

To turn a soft weight gradient into a sharp cutoff, select a group in **Vertex Weight Edit**. In **Falloff**, set **Type** to **Median Step**. At full influence, weights below 0.5 become zero and weights at or above 0.5 become one. Click the double arrow to reverse the result.

Inverted Linear, Sharp, Smooth and Median Step now process weights in batches. With no mask, normalization or group membership changes, the modifier uses scratch space for at most 512 vertices. On a mesh with 500,000 vertices, this saves about 8 MB of temporary storage on Windows x64.

### Make Planar Faces

To flatten a patch of uneven faces, select them in Edit Mode, press **F3** and choose **Make Planar Faces**. Press **F9** to adjust **Factor** and **Iterations**. A factor of 0.5 moves each vertex halfway toward its target on each pass.

Meldor now batches the calculation for selections of 64 faces or more. Each face keeps its original plane across passes. Where faces share a vertex, their targets are averaged, so the result may still have a slight bend.

### AI Live

In Object Mode, select an object and press **N** in the 3D Viewport. Open **Meldor → AI Live**. Leave **Local** selected, type `move 1 0 0` and choose **Preview**. Check the object name and the proposed move before you click **Apply**. Watch the object move one unit along X. Press **Ctrl+Z** to undo.

Local commands work offline. Try `rotate 0 0 30` or `scale 1.2 1.2 1.2`. For free-form requests, allow online access in System preferences and choose **ChatGPT · Codex** (requires Codex and an eligible plan) or **OpenAI API** (separately billed). Sending a message shares your text with the provider. Meldor does not attach your project. Stopping the wait discards the reply, but the request may still count toward usage.

Use **Start AI Live** only with a trusted local agent. While that session is open, local programs can submit edits directly. Choose **Stop AI Live** when you finish.

Both the Windows and Linux builds compile Meldor’s Rattle geometry modules in Rust compatibility mode. We tested the Linux build on Ubuntu 24.04.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版と Linux x86_64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.29.35)

[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.29.35/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.29.35/meldor/AI.ja.md)

### 0.29.35 の変更点

ジオメトリノードの「要素をスケール」で面または辺を選び、均一モードで中心と倍率を固定すると、共有する頂点も一度の計算で拡縮します。要素ごとに中心や倍率が変わる場合は、つながった部分ごとの平均を使います。

モデリングスクリプトの uv_sphere は、面の開始位置、頂点番号、UV を出力用の配列に直接書き込みます。

UV エディターの中心結合と X・Y・自動整列では、選択を読み取るときに操作に必要な座標を集計します。

### 0.29.34 の変更点

UVエディターの中心結合とX・Y・自動整列では、操作開始時の選択を使います。共有位置にある選択済みのUVが一緒に動き、整列の平均値は倍精度で計算します。

### 0.29.33 の変更点

UV球の作成時に、緯度ごとの半径と高さ、経度ごとの方向を一度だけ計算するようにしました。

### 0.29.32 の変更点

造形台本や材質のベイクで、形状と画像のデータをまとめて符号化するようにしました。保存内容と転送形式は変わりません。

### 0.29.31 の変更点

格子の面の開始位置と角を配列に直接書き込み、面ごとに一時配列を作る処理を省きました。

### 0.29.30 の変更点

Windowsで大きなメッシュの手編集を検出する処理を高速化しました。保存済みの照合値は変わりません。

### 0.29.29 の変更点

造形台本で面ごとの平滑化を一度で反映し、大きなメッシュの頂点番号や出典をまとめて転送するようにしました。

### 0.29.28 の変更点

造形台本の適用時に、メッシュのデータを配列でまとめて転送するようにしました。旧版で保存した台本を初めて更新するときは、部品を置き換える前に新旧の形式で形状を照合します。

### 0.29.27 の変更点

手編集の有無を調べるときに、Blenderのメッシュ属性をまとめて読み取るようにしました。造形台本では面の平滑化を一括で反映し、UV座標の転送も効率化しました。保存した台本の部品の識別値は変わりません。

### 0.29.26 の変更点

造形台本で部品の変更を調べるとき、Rattleから受け取って検査した形状データをそのまま使い、同じ配列を再びJSONに変換する処理を省きました。旧版の台本を更新するときは、保存済みの形状と照合してから識別値を切り替えます。

### 0.29.25 の変更点

造形台本で形状を報告するとき、辺を並べ替えずに面ごとの使用回数を数えるようにしました。連続して編集や検査を行うときの集計時間を短縮します。符号付き体積は、面の向きがそろった閉じた形状だけで計算します。

### 0.29.24 の変更点

造形台本の rotate で、大きな角度を指定すると回転に失敗する不具合を修正しました。たとえば rotate A z 6000 で、rotate A z 240 と同じ向きになります。指定できる角度はマイナス36,000度より大きく、36,000度より小さい範囲です。

### 0.29.23 の変更点

造形台本の実行時に、受け取った形状を調べる関数の呼び出し回数を減らし、辺の一覧を複製する処理を省きました。辺の指定が壊れていた場合は、作品に反映する前に台本のエラーとして知らせます。

### 0.29.22 の変更点

造形台本で材質のある部品と無材質の部品を結合すると、順番によって無材質の面に相手の色が付く不具合を修正しました。どちらを先に指定しても無材質の面は既定の色を保ち、名前と設定がすべて既定値と一致する材質枠があれば再利用します。結合や材質指定で台本全体の材質枠が4,096個を超える場合は、部品を変更する前に処理を止めます。

### 0.29.21 の変更点

部品の組み立てや更新で、形状と配置を識別する値を一度だけ計算し、変更の判定と保存の両方に使います。大きな格子を作る造形台本でも処理時間が短くなります。手作業で編集した部品や外部から参照されている部品の保護は引き続き有効です。

### 0.29.20 の変更点

すべての面が平滑な曲面の部品で、仕上げが `wide`、`narrow`、`panorama`、`armor` のいずれかなら、自動で UV を付けるときに、頂点と面の中心の角度を Meldor 本体でまとめて計算します。角度と高さの範囲、装甲（`armor`）の模様を何回繰り返すかは Rattle で決めます。対象になる部品の条件は変わりません。頂点間の角度の差がごく小さいときに、模様の横幅が潰れて縦線になる不具合も修正しました。

### 0.29.19 の変更点

台本から曲面の部品を作るとき、全ての面が平滑で、仕上げが `wide`、`narrow`、`panorama`、`armor` のいずれかなら、自動生成する UV をまとめて計算します。仕上げごとの模様の大きさと位置は従来どおりです。編集モードでの処理、一部の面だけの指定、平滑でない面を含む部品、UV を指定した部品には従来の方法を使います。頂点数または面の角の総数が 4,194,304 を超える場合も同様です。

### 0.29.18 の変更点

台本から部品の UV を作るとき、既にシャープに指定した辺はそのまま残ります。平滑な2面が共有する辺では、面法線の内積と 0.55 ラジアン（約31.5度）の余弦を比べてシャープにするかを判定します。この角度のごく近くでは丸めの影響で、0.29.17 と判定が変わる場合があります。部品を作り直したときは、浅く折れた部分の陰影を確認してください。

### 0.29.17 の変更点

台本から部品を作るとき、自動の平面投影では Rattle が共有頂点を直接読み取り、角度の判定が必要な辺を選びます。角度は引き続き Blender が計算します。台本で指定した UV は面の角ごとの順序を保ちます。

### 0.29.16 の変更点

UV エディターの「アイランドを整列/揃える」で、多数の三角形が1点に集まるメッシュの処理に Rattle を使えるようになりました。円すいの底を細かく分割した形状などが対象です。

編集モードで1つのメッシュの面と UV をすべて選択し、UV エディター上で **F3** を押して「アイランドを整列/揃える」を検索します。一部だけを選択した場合、面の間にシームを付けた場合、隣り合う UV にごく小さなずれがある場合は、従来の処理を使います。

### NURBS 曲面の編集

NURBS 曲面の編集中に、曲面の形を Rattle で計算し直すようになりました。ボトルの側面のように、端と端がつながった曲面にも対応しています。

NURBS 曲面を選び、**Tab** で編集モードに入ります。制御点を選んで **G** で動かすと、周囲の曲面も一緒に変わります。制御点が曲面を引き寄せる強さは、重みで調整できます。

### 新規オブジェクトにフック

頂点を選択せずに「新規オブジェクトにフック」を使うと、エンプティがメッシュから遠く離れた場所にできることがありました。使用中の頂点グループの中心に配置するよう修正しました。

### 地形の段差をなだらかにする

「スムーズ」モディファイアーの「頂点グループ」が空欄のとき、Rattle で計算するようになりました。

段差のある地形を真上から見た形を保ちながら、斜面をなだらかにできます。**Alt+D** でリンク複製し、元の地形の横に置きます。複製した方に「スムーズ」を追加し、軸は **Z** だけを有効にします。「リピート」を 24 にして「係数」を 0 から 1 に動かすと、元の地形には段差が残り、複製した方だけがなだらかになります。

### ウェイトペイント

「自動正規化」を有効にしてグラデーションをかけると、選択していない頂点のウェイトまで変わったり、マウスのボタンを離したときにウェイトがプレビューとずれたりする問題を修正しました。

### 法線に沿ったディスプレイス

リングを太くするには、「ディスプレイス」モディファイアーを追加し、「方向」を「法線」にします。テクスチャと頂点グループを空欄にして、「中間レベル」と「強さ」をどちらも 0.5 にすると、各頂点が法線に沿って 0.25 単位動きます。リングの外周が広がり、内側の穴は小さくなります。

テクスチャと頂点グループが空欄のとき、「法線」と「カスタム法線」での移動に Rattle を使います。メッシュに保存したカスタム法線も含め、法線の向きは Blender の計算結果を使います。

### ディスプレイスの軸方向の移動

パネルの原点をそのままにして、板だけを枠から浮かせるには、「ディスプレイス」モディファイアーを追加し、「方向」を「Z」にします。「中間レベル」が 0.5 で「強さ」が 2 なら、板はローカル Z 軸に沿って 1 単位上がります。「強さ」を −2 にすると逆向きに動きます。

ローカルとグローバルのどちらでも、X・Y・Z 軸方向の移動に Rattle を使うようにしました。テクスチャと頂点グループを両方とも空欄にすると、この計算が使われます。

### 長い NURBS カーブの編集

長い NURBS カーブで制御点を動かしたときの再計算を速くしました。制御点が 128 個以上のスプラインでは、直前の計算で見つけた区間を起点に、Rattle で次の区間を探します。

長い NURBS カーブを選び、**Tab** で編集モードに入ります。制御点を選び、**G** で移動してみてください。設定の変更は不要です。

### シンプル変形の「曲げ」

パイプを曲げるとき、同じ断面にある頂点には同じ角度の回転がかかります。「シンプル変形」の「曲げ」で、この回転の計算結果を再利用するようにしました。

長さ方向に何度か分割したメッシュを選び、「シンプル変形」モディファイアーを追加します。「曲げ」を選び、角度と軸を調整してください。原点のオブジェクトと頂点グループがどちらも未指定なら、Rattle で計算します。どちらかを指定した場合は Blender の従来の計算を使います。

### AI Live と Build モディファイア

オブジェクトモードで部品を選び、3Dビューで **N** を押して **Meldor → AI Live** を開きます。接続先を **Local** にして「幅だけ2倍にして」と入力し、**確認** を押します。部品名を確かめて **適用** を押すと、部品のローカル X 軸方向だけが2倍に伸び、Y 軸と Z 軸の倍率は変わりません。

チャットの動作速度は標準で **2倍** です。**1〜4倍** から選べます。操作の途中でも同じ3Dビューで **↑** または **↓** を押すと速度が変わります。途中で取り消すには **Esc**、完了後に元に戻すには **Ctrl+Z** を押します。

Build モディファイアでは、各フレームに表示する頂点・辺・面の数をRattleで計算します。ランダム表示をオフにすると、表示順の一時リストを作らずに処理します。

### メッシュの原点設定

部品が離れた場所を中心に回転するときは、オブジェクトモードで部品を選び、**オブジェクト → 原点を設定 → 原点をジオメトリへ移動** を実行します。直後に F9 を押し、中心を **中点** にすると、形状はその場に残り、原点を示すオレンジの点が頂点の平均位置に移ります。

頂点数が1,024以下のメッシュでは、この計算にRattleを使うようにしました。これを超えるメッシュでは、引き続きBlenderの並列計算を使います。

### チャイルドコンストレイント

動く手にカップを持たせるときは、カップに「チャイルド」コンストレイントを追加して手をターゲットに指定し、「逆補正を設定」を押します。カップを手の原点に移さず、今の位置から手の動きに追従させられます。

オブジェクトとポーズボーンの逆補正にRattleを使うようにしました。計算結果が精度の基準を満たさない場合は、Blender従来の計算を使います。操作手順は同じです。

### メッシュと曲線の編集

編集モードで隣り合う2面の共通の辺を選び、**メッシュ → Meldor 形状編集 → 辺を回転** を使います。逆向きに回すときは「反時計回り」を有効にします。三角形の並びを整えるには、面を選び「面を整える」を使います。「角度の上限」を下げると、折れ曲がりが大きい辺を残せます。

どちらも編集したコピーを作ります。元のメッシュを共有するほかの物体は変わりません。初期設定では、面積がゼロの面や、隣り合う面の向きが食い違う辺が増える場合に編集を止めます。

オブジェクトに親を設定するときの逆行列の計算を更新しました。誤差が大きくなりそうな場合は従来の計算を使います。マテリアルノードのベクトル演算と色の混合処理も更新しました。

曲線に沿って変形するときは、Blenderと結果がずれる可能性がある形も調べます。該当する場合はメッシュを変更せず、「カーブ」モディファイアーの使用を案内します。

### シンプル変形のテーパー

円柱の片端を細くするには、「シンプル変形」モディファイアーで「テーパー」を選びます。直立した円柱なら軸を「Z」にして「係数」を動かします。係数の正負を逆にすると、細くなる側が入れ替わります。「X」をロックすると、Y方向の幅だけが変わります。

「原点」と「頂点グループ」が空欄のときは、頂点を並列で計算します。どちらかを指定した場合は従来の計算方法を使います。

### シンプル変形のストレッチ

「シンプル変形」モディファイアーを追加し、「ストレッチ」と変形する軸を選びます。「係数」をドラッグしてメッシュを伸び縮みさせます。中央で伸び縮みさせたいときは「リミット」を0.25と0.75に設定します。両端は中央の伸び縮みに合わせて移動します。

「原点」と「頂点グループ」が空欄のときは、頂点座標のコピーを作らずに並列で計算します。軸のロックも使えます。原点や頂点グループを指定した場合は従来の計算方法を使います。

### 頂点グループでマスク

メッシュの一部だけを表示するには、「マスク」モディファイアーを追加し、「頂点グループ」で対象のグループを選びます。「スムーズ」をオフにして「しきい値」を0.5にすると、ウェイトが0.5を超える頂点だけが残ります。左右の矢印を押すと表示が反転し、ちょうど0.5の頂点も含めて0.5以下が残ります。

残す頂点の番号が連続しているときは、属性をまとめてコピーするようにしました。「スムーズ」を使う場合とアーマチュアでマスクする場合は従来どおりです。

### 頂点ウェイト編集

ウェイトのグラデーションを途中でくっきり分けるには、「頂点ウェイト編集」でグループを選び、「減衰」のタイプを「中央値ごと」にします。影響が最大なら0.5未満が0、0.5以上が1になります。左右の矢印を押すと結果が反転します。

線形の反転、シャープ、スムーズ、中央値ごとの4方式で、ウェイトをまとめて計算するようにしました。マスク、正規化、グループへの追加・削除を使わない場合、作業用の領域は最大512頂点分です。Windows x64版では50万頂点のメッシュで一時メモリを約8 MB節約できます。

### 面を平坦化

凹凸のある部分を平らにするには、編集モードで面を選択し、**F3** で「面を平坦化」を検索して実行します。**F9** で係数と繰り返し回数を調整できます。係数を0.5にすると、1回ごとに各頂点が目標までの半分だけ移動します。

64面以上を選んだときの計算をまとめて処理するようにしました。繰り返す間も各面の基準平面は変わりません。隣り合う面で頂点を共有している場合は、移動先を平均するため、わずかに曲がりが残ることがあります。

### AI Live

オブジェクトモードで対象を選び、3Dビューで **N** キーを押して **Meldor → AI Live** を開きます。接続先を **Local** のまま「右に1動かして」と入力し、**確認** を押します。対象の名前と移動量を確認して **適用** を押すと、X方向に1移動します。**Ctrl+Z** で元に戻せます。

「Z軸に30度回転」「1.2倍にして」などの定型指示は通信なしで使えます。自由な文章で指示するには、設定の「システム」でオンラインアクセスを許可し、**ChatGPT · Codex**（Codexと対象プランが必要）か **OpenAI API**（別料金）を選びます。送信時には入力文を接続先に送ります。作品は添付しません。応答待ちをやめると返答を破棄しますが、送信分は利用枠や料金に計上される場合があります。

「ライブ操作を開始」は信頼できる外部エージェントと連携するときだけ使ってください。連携中は同じパソコンのプログラムから直接操作できます。使い終わったら「ライブ操作を停止」を押してください。

Windows 版と Linux 版では、Rattle の形状計算モジュールを Rust 互換モードでビルドします。Linux 版は Ubuntu 24.04 で動作を確認しました。

---

<!--
Keep this document short & concise,
linking to external resources instead of including content in-line.
See 'release/text/readme.html' for the end user read-me.
-->

> [!IMPORTANT]
> Cloning from this [GitHub mirror](https://github.com/blender/blender) may cause Git LFS errors. To avoid this, use `GIT_LFS_SKIP_SMUDGE=1` when doing your initial clone.  
> See [the documentation](https://developer.blender.org/docs/handbook/contributing/using_git/clone_update/#github-mirror) for full instructions.

Blender
=======

Blender is the free and open source 3D creation suite.
It supports the entirety of the 3D pipeline—modeling, rigging, animation, simulation, rendering, compositing,
motion tracking and video editing.

![Blender screenshot](https://code.blender.org/wp-content/uploads/2018/12/springrg.jpg "Blender screenshot")

Project Pages
-------------

- [Main Website](http://www.blender.org)
- [Reference Manual](https://docs.blender.org/manual/en/latest/index.html)
- [User Community](https://www.blender.org/community/)

Development
-----------

- [Build Instructions](https://developer.blender.org/docs/handbook/building_blender/)
- [Code Review & Bug Tracker](https://projects.blender.org)
- [Developer Forum](https://devtalk.blender.org)
- [Developer Documentation](https://developer.blender.org/docs/)


License
-------

Blender as a whole is licensed under the GNU General Public License, Version 3.
Individual files may have a different but compatible license.

See [blender.org/about/license](https://www.blender.org/about/license) for details.
