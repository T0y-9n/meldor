# Meldor 0.28.7

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.7)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.7/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.7/meldor/AI.en.md)

## What's new in 0.28.7

If you have a face rig with a separate shape key for each expression, applying the object’s scale also updates every expression. In Object Mode, select the mesh and choose **Ctrl+A → Scale**. Check the result by moving the sliders in **Object Data Properties → Shape Keys**.

Meldor now processes positions from multiple shape keys in parallel using Rattle. This applies to meshes with at least 1,024 vertices and four key blocks, including the basis. Smaller meshes keep the previous behavior.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.7)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.7/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.7/meldor/AI.ja.md)

### 0.28.7 の変更点

表情ごとにシェイプキーを作った顔モデルでは、オブジェクトのスケールを適用すると、各表情の頂点も変換されます。オブジェクトモードでメッシュを選び、**Ctrl+A → スケール**を実行します。適用後は「オブジェクトデータプロパティ → シェイプキー」のスライダーを動かして表情を確認できます。

複数のシェイプキーの頂点をRattleで並列処理するようにしました。対象は頂点が1,024個以上あり、基準の形を含めてシェイプキーが4個以上あるメッシュです。小さなメッシュでは従来の処理を使います。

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
