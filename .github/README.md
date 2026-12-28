# Meldor 0.28.4

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.4)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.4/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.4/meldor/AI.en.md)

## What's new in 0.28.4

To turn a texture on a square panel, select its face in Edit Mode and choose **Face → Face Data → Rotate UVs**. Enable **Counter Clockwise** to turn it the other way. The UVs move one corner at a time. Pinned corners keep their pins.

Rotate and Reverse now use a faster path when the selected faces are triangles or quads. This works on the active UV map and on color attributes stored at face corners. If the selection includes a face with five or more sides, Meldor uses the previous method for that mesh.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.4)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.4/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.4/meldor/AI.ja.md)

### 0.28.4 の変更点

四角いパネルの模様の向きを変えるには、編集モードで面を選び、「面 → 面データ → UVを回転」を選びます。逆方向に回すには反時計回りを選びます。UV座標が角一つ分ずつ移動し、ピン留めは元の角に残ります。

選択した面が三角形と四角形だけのとき、UVと色の回転・反転を高速化しました。対象は使用中のUVマップと、面の角に保存したカラー属性です。五角形以上の面を含む場合は、そのメッシュを従来の方法で処理します。

WindowsではRattleの形状計算モジュールをRust互換モードでビルドします。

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
