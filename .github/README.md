# Meldor 0.27.0

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.0)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.0/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.0/meldor/AI.en.md)

## What's new in 0.27.0

Select your Bézier splines and set the spline type to **NURBS**. When you convert all splines at once, Meldor writes positions, radii and tilt directly into the new curves if there are at least 4,096 control points in total and no other point attributes to transfer.

For smaller sets, partial selections or custom point attributes, Meldor uses the standard conversion. There’s no new setting to turn on.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.0)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.0/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.0/meldor/AI.ja.md)

### 0.27.0 の変更点

ベジェ曲線を選び、スプラインのタイプを **NURBS** に変更します。すべてのスプラインをまとめて変換し、制御点が合計4,096点以上で、座標のほかに引き継ぐ点属性が半径と傾きだけなら、変換先に直接書き込みます。

制御点が少ない場合、一部だけを選んだ場合、独自の点属性がある場合は標準の処理を使います。設定を切り替える必要はありません。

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
