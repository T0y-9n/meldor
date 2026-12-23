# Meldor 0.26.0

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.26.0/meldor/GUIDE.ja.md) · [AI向けの実行例](https://github.com/T0y-9n/meldor/blob/meldor-v0.26.0/meldor/AI.ja.md)

[English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.26.0/meldor/GUIDE.en.md) · [Examples for AI agents](https://github.com/T0y-9n/meldor/blob/meldor-v0.26.0/meldor/AI.en.md)

Meldorはゲーム用の3D素材を作り、形を検査できる造形ソフトです。形状の計算にはRattleを使います。

材質やディスプレイスで付けた凹凸を、編集できるメッシュに移せます。オブジェクトモードで「オブジェクト」の「モディファイアー」から「複製に変位を適用」を選びます。元の形と設定が残るので、深さを変えて比べられます。

材質から作るときは、辺の途中のずれを測り、指定した上限まで必要に応じて細分割します。面がつぶれたり部品が裏返ったりしたときは「反転時に強さを調整」を選ぶと、強さを下げて調べ直します。

Meldor is a 3D modeling application for making and inspecting game assets. It uses Rattle for geometry calculations.

Turn relief from a material or a Displace modifier into an editable mesh. In Object Mode, open **Object**, then **Modifiers**, and choose **Displace a Copy**. The original keeps its shape and settings so you can compare different depths.

For material displacement, Meldor measures how far the surface bends along edges and adds subdivision levels as needed, up to the limit you set. If faces collapse or a component turns inside out, enable **Reduce Strength if Needed** to try a lower strength and check the result again.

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
