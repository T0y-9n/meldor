# Meldor 0.28.2

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.2)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.2/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.2/meldor/AI.en.md)

## What's new in 0.28.2

**Smooth** takes less time in Edit Mode and Weight Paint. On a grid of 25,600 vertices with four vertex groups, eight passes in Weight Paint took 6.89 ms in 0.28.2 and 10.66 ms in 0.28.1. These are medians of 30 runs on one Windows PC, with all groups selected and Expand/Contract set to zero.

To soften a sharp transition between bone weights, switch to Weight Paint and choose **Weights → Smooth**. Adjust **Iterations** to control how many times the weights are averaged.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.2)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.2/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.2/meldor/AI.ja.md)

### 0.28.2 の変更点

編集モードとウェイトペイントで、頂点の重みを滑らかにする処理を高速化しました。25,600頂点の格子で全4グループを対象に、膨張・収縮をゼロにして8回反復した場合、ウェイトペイントでの処理時間は0.28.1の10.66ミリ秒から6.89ミリ秒に短縮しました。同じWindows PCで各版を30回測った中央値です。

ボーンの影響が急に切り替わる部分をなだらかにするには、ウェイトペイントで **「ウェイト」→「スムーズ」** を選びます。反復回数を増やすと、周囲の頂点との重みの差が少しずつ小さくなります。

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
