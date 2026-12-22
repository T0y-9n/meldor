# Meldor 0.25.0

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.0/meldor/GUIDE.ja.md) · [English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.0/meldor/GUIDE.en.md)

[AI向けの実行例](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.0/meldor/AI.ja.md) · [Examples for AI agents](https://github.com/T0y-9n/meldor/blob/meldor-v0.25.0/meldor/AI.en.md)

Meldorはゲーム用の3Dモデルを作り、形や動きを確かめるためのソフトです。形状の計算にはRattleを使います。

面を並べて格子やかごの形を決め、辺に沿って枠を作れます。オブジェクトモードで「モディファイアー」から「複製をワイヤーフレーム化」を選びます。元のメッシュは残るので、枠の太さや角の形を変えて試せます。

枠が交差したときは、検査を通った細い候補があれば太さを提案します。幅を変えるかどうかは選べます。模様を貼るときは「枠用のUVを作る」を選ぶと、元のUVを残して複製に新しいUVを展開します。

Meldor is a 3D modeling application for making and inspecting game assets. It uses Rattle for geometry calculations.

Lay out the openings of a grille or basket with a mesh, then turn its edges into bars. In Object Mode, choose **Wireframe a Copy** from the **Modifiers** menu. The original mesh stays in the scene so you can try different widths and corner shapes.

When bars cross, Meldor suggests a narrower width if one passes inspection. You decide whether to apply it. For a textured frame, choose **Create Frame UV** to unwrap the copy and keep the original UV maps.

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
