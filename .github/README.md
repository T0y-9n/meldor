# Meldor 0.28.3

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.3)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.3/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.3/meldor/AI.en.md)

## What's new in 0.28.3

**Randomize** now runs faster on large UV selections. With 10,000 of 13,334 islands selected, the median time fell from 270 ms in 0.28.2 to 185 ms in 0.28.3. We alternated between the two Windows builds for 40 runs each, excluding viewport redraws.

To vary a repeating texture, select islands in the UV Editor and choose **UV → Transform → Randomize**. Adjust the rotation or scale, then change **Random Seed** to try another arrangement.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.3)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.3/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.3/meldor/AI.ja.md)

### 0.28.3 の変更点

多数のUVアイランドをまとめてランダムに配置する処理を高速化しました。13,334個のうち1万個を選択し、同じWindows PCで両版を交互に各40回測りました。画面の再描画を除いた処理時間の中央値は、0.28.2の270ミリ秒から0.28.3の185ミリ秒に短縮しました。

繰り返し模様に変化をつけるには、UVエディターでアイランドを選び、UVメニューのトランスフォームからランダム化を実行します。回転や拡大率を調整し、乱数のシードを変えると別の配置を試せます。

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
