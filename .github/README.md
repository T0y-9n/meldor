# Meldor 0.24.6

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.24.6/meldor/GUIDE.ja.md) · [English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.24.6/meldor/GUIDE.en.md)

[AI向けの実行例](https://github.com/T0y-9n/meldor/blob/meldor-v0.24.6/meldor/AI.ja.md) · [Examples for AI agents](https://github.com/T0y-9n/meldor/blob/meldor-v0.24.6/meldor/AI.en.md)

Meldor はゲーム向けの3Dモデルを作り、形や動きを確かめるためのソフトです。形状の計算にはRattleを使います。

人型のモデルから体の22本のボーンを取り出し、両手の指までそろっていれば計52本に整理できます。動作を選んで同じ骨格にまとめたり、別の体格のモデルへ移したりできます。元の骨格と動作はそのまま残ります。

歩くときは自然でも、梯子を下りるとひざが伸びすぎることがあります。そんなときは複数の動作を選び、同じ重みで試せます。確認用の複製と元の素体を同じ姿勢で切り替えてください。

0.23系で加わった3Dビューの比較では、減面前と減面後の境界をドラッグできます。視点や表示方法を変えながら輪郭と表面を見比べて、必要なときだけ複製を作ります。

Meldor is a 3D modeling application for making and inspecting game assets. It uses Rattle for geometry calculations.

Extract 22 body bones from a humanoid model, or 52 bones when both hands have complete finger chains. Pick the actions to keep together on one rig or transfer a motion to a model with different proportions. The original rig and actions stay in place.

A knee that looks fine in a walk can stretch too far on a ladder. Fit one set of weights across the actions you choose. Pause at any pose and switch between the original body and the preview.

The 3D Viewport comparison introduced in the 0.23 series lets you drag a divider between the original mesh and a reduced version. Orbit the view or change the shading to check the outline and surface before creating a copy.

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
