# Meldor 0.25.1

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.1/meldor/GUIDE.ja.md) · [AI向けの実行例](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.1/meldor/AI.ja.md)

[English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.1/meldor/GUIDE.en.md) · [Examples for AI agents](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.1/meldor/AI.en.md)

Meldorはゲーム用の3D素材を作り、形を検査できる造形ソフトです。形状の計算にはRattleを使います。

取っ手や支柱の中心を通る線をメッシュの辺で描き、「オブジェクト」の「モディファイアー」から「辺から肉付け」を選びます。元の辺を残して、両端をふさいだ立体を作れます。スキンで各点の太さを決めてある場合は、その設定を使います。

内側に折れ込む角があれば「半径を局所調整」を試してください。曲がり角の近くで半径を小さくし、表面全体を再検査します。この版では、枝分かれのない開いた線と孤立した点を扱えます。

Meldor is a 3D modeling application for making and inspecting game assets. It uses Rattle for geometry calculations.

Draw the centerline of a handle or support with mesh edges. In Object Mode, open **Object**, then **Modifiers**, and choose **Skin from Edges**. Meldor creates a capped surface and keeps the original edges. If you have a Skin modifier, Meldor uses its radii and roots.

If a bend folds inward, try **Fit Radius at Bend**. Meldor tests smaller radii near the fold and checks the whole surface again. This release supports open chains without branches and isolated points.

Blender 5.3.1から派生したWindows x64向けのソース版です。  
This is a Windows x64 source release based on Blender 5.3.1.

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
