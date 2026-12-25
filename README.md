# Stellarry_GNAT星球勘测器 v8.4.2-Framework

Stellarry_GNAT Planet Surveyor v8.4.2-Framework

勘测器用于在《无人深空》中查找乐土星球。可以按类别、评分、草色、树号等条件筛选，也可以直接输入坐标查看星球信息，不用先传送到目标星球。

**勘测期间不建议同时游玩。** 使用筛选器后，游戏卡顿可能会减轻。运行流畅时可以在本星系内活动，但不要跳跃星系，否则游戏可能直接崩溃。传送、重载或退出游戏前，先点「停止」，等任务结束。暂停或最小化到托盘都不会结束任务。二筛需要从游戏补充信息时也一样。

Planet Surveyor helps you find paradise planets in *No Man’s Sky*. Filter by planet type, score, grass color or tree ID, or enter an address to preview a planet without traveling there.

**Avoid playing while a survey is running.** A filter may reduce lag. If the game runs smoothly, you can explore the current system, but jumping to another system may crash the game. Click **Stop** and wait for the task to finish before teleporting, reloading or quitting. Pausing or minimizing to the tray leaves the task active. The same precautions apply when a secondary filter requests additional data from the game.

## 首次使用 / Getting started

1. 完整解压后双击 `Stellarry_GNAT.exe`，保留同目录下的 `framework` 文件夹。一分钟内按界面提示输入 `我已确认并同意协议`。`_en` 包默认英文，英文界面请输入 `I agree to the terms`。
2. 启动游戏并载入存档。打开「设置 → 游戏与存档」，点「刷新进程」，按 PID 和路径选择当前运行的 `NMS.exe`。
3. 选好进程后直接点「自动校准游戏版本」，不用先保存设置。校准结束后查看各项功能是否可用。游戏更新后需要重新校准。

只勘测和预览不需要在设置里选存档。使用传送前，先备份游戏存档，再按名称和栏位选中游戏当前载入的存档，点「保存并完成」。**传送会改写该存档的恢复点并重载，未保存的进度可能丢失。**

1. Extract the entire archive and keep the `framework` folder beside `Stellarry_GNAT.exe`. Double-click the EXE. The `_en` package defaults to English. Within one minute, type `I agree to the terms` in English or `我已确认并同意协议` in Chinese, as shown on screen.
2. Launch the game and load your save. In **Settings → Game and save**, refresh the process list and identify your `NMS.exe` by its PID and path.
3. Start automatic game version calibration. You can do this before saving your settings. Check which features are available afterward. Recalibrate after game updates.

Surveys and previews do not require a save selection. Before teleporting, back up your saves, select the loaded save by name and slot, then save your settings. **Teleporting overwrites and reloads that save’s restore point. Unsaved progress may be lost.**

## 勘测和坐标预览 / Surveys and previews

左上角选择 V2.0 和「通用（无筛选条件）」，勾选需要的星球类别，展开「搜索参数」，填写周目数和最低分，点「开始勘测」。

坐标会先记录为待处理预约，完整结果写入数据库后才算已完成。停止、异常退出或断电后，下一次同一周目勘测会优先补扫未完成预约，不会因为预约记录而永久漏掉坐标。

通用筛选器不额外加条件，界面设置的类别和最低分仍然有效。例如只勾选浮花，最低分填 100，99 分的浮花和 110 分的巨树都不会收录。

已有坐标时，先选周目，再在顶部输入 12 位传送门坐标，点「生成」。例如欧几里得选第 1 周目，坐标填 `2108FE3B35A2`。同一坐标在不同周目可能对应不同星球。

点击已收录星球，默认显示评分和筛选用到的信息。停止任务后点「生成完整信息」，可以查看树木、草地、动物等外观。动物图片为物种原型参考。

Select V2.0 and the universal filter in the upper left. Choose planet types, expand the search parameters, enter the galaxy number and minimum score, then start the survey.

Coordinates are recorded as pending work before generation and are marked complete only after the full result is written to the database. After a stop, crash or power loss, the next survey of the same galaxy retries pending reservations first, so a reserved coordinate is not silently lost.

The universal filter adds no conditions. Your planet types and minimum score still apply. For example, if you select only floating flowers and set the minimum to 100, neither a floating-flower planet scoring 99 nor a giant-tree planet scoring 110 will be saved.

To preview an address, select the galaxy first, enter the 12-digit portal address at the top and click **Preview**. For example, use galaxy 1 for Euclid and enter `2108FE3B35A2`. The same address can lead to different planets in different galaxies.

Select a saved planet to see the fields used for scoring and filtering. Stop the survey and generate full details to preview trees, grass and fauna. Animal images show species archetypes.

## 评分、收藏和导出 / Scoring, favorites and exports

- **切换评分**：V2.0 有类地和乐土两套评分。标A、标B、巨树、丛林默认按类地评分，其他适用类别按乐土评分。绿色圆形 R 表示类地评分达标。停止任务后，点详情右上角的分数可切换适用的评分体系。从收录列表切换会保存新分数，普通坐标预览只临时切换。
- **收藏坐标**：点星球名称旁的星星收藏或取消收藏。点等级栏左侧的星星打开当前库的收藏夹。
- **导出图片和表格**：PNG 保存当前详情，需要完整档案时先生成完整信息。Excel 导出当前周目所选等级的全部记录。在收藏夹内导出则包含整个收藏夹。
- **二次筛选**：勾选「数据库二次筛选」，选择二次筛选器，点「开始二次筛选」。结果单独保存，取消勾选即可回到一次库。详细说明第 7 节附有示例。
- **校准上传状态**：在游戏中上传后，点详情里的「校准上传状态」重新查询。该按钮不执行上传，「未确认」也不代表「未上传」。

- **Scoring**. V2.0 uses Earth-like and Paradise scores. Standard A, Standard B, Giant Trees and Jungle default to Earth-like scoring. Other eligible types use Paradise scoring. A green R means the planet meets the Earth-like criteria. After stopping, click the score in the upper right to switch systems. This saves the new score for a listed planet. Changes in an address preview are temporary.
- **Favorites**. Click the star beside a planet’s name to add or remove it. The star to the left of the grades opens favorites for the current database.
- **Exports**. PNG captures the current details. Generate full details first for a complete image. Excel includes all records in the selected grade and galaxy, or all favorites when exported from Favorites.
- **Secondary filtering**. Enable database secondary filtering, choose a filter and start it. Results are stored separately. Clear the checkbox to return to the original database. See section 7 of the detailed guide for an example.
- **Upload status**. After uploading in the game, refresh the upload status in the details panel. This only checks the status. An unconfirmed result does not mean the planet has never been uploaded.

## 从旧版迁移 / Migrating from an earlier version

退出旧版，备份 `user_data` 和 `framework`，新版解压到另一个文件夹。v8.4.2 只附带 V2.0 和通用筛选器。旧库使用其他模板的，先导入并选回原来的评分版本和筛选器，再到「设置 → 勘测与刷新 → 导入旧勘测器数据库」选择旧目录或数据库文件。

手动选择文件时，一次库选 `Nromal` 文件夹里的 `finder.sqlite3`，二筛库选对应二次筛选器文件夹里的同名文件。

收录和收藏直接合并到新版当前数据库，同一周目的重复坐标保留现有记录。导入不会修改旧库，也不会替换当前勘测进度。

Close the previous version, back up `user_data` and `framework`, and extract the new release into a separate folder. Version 8.4.2 includes only V2.0 and the universal filter. Import and select any other profiles and filters used by your old database first. In **Settings → Survey and refresh**, choose the database import option and select the old folder or database file.

For manual selection, choose `finder.sqlite3` under `Nromal` for the primary database or the file of the same name under the relevant secondary filter’s folder.

Records and favorites merge into the current database. Existing records take precedence for duplicate addresses in the same galaxy. Importing preserves both the old database and your current survey progress.

## 使用说明和模板教程 / Guides and templates

- [详细使用说明](详细使用说明.txt)：等级设置、二筛、传送、数据库管理、主题和常见问题。
- [中文 TXT 教程](评分版本与筛选器模板制作教程.txt)：评分项、草色、树号和组合筛选条件。
- [JSON 教程](JSON评分版本与筛选器制作教程.txt)：多套评分、标签、复杂条件和二次筛选器。

- [Detailed guide](详细使用说明.txt) (Chinese). Grades, secondary filtering, teleportation, databases, themes and troubleshooting.
- [TXT templates](评分版本与筛选器模板制作教程.txt) (Chinese). Scoring rules, grass colors, tree IDs and combined conditions.
- [JSON templates](JSON评分版本与筛选器制作教程.txt) (Chinese). Multiple scoring systems, tags, complex conditions and secondary filters.

## 联系方式 / Contact

作者：星空，QQ：3050703251、2707630187  
重要数据提供：北海星辰，QQ：292409758  
类地乐土评分标准：狐狸与九月心。压缩包内附 2.0 评分图。

Author: 星空 (QQ 3050703251 or 2707630187)  
Key data contributor: 北海星辰 (QQ 292409758)  
Earth-like and Paradise scoring criteria by 狐狸与九月心. The V2.0 scoring chart is included in the archive.

交流QQ群：1群 884609884（如满请加 2群或 3群），2群 618088968，3群 50056075。  
更新通知QQ群：341814940

Community QQ groups: 884609884 (Group 1), 618088968 (Group 2) and 50056075 (Group 3). If Group 1 is full, join Group 2 or 3.  
QQ group for update announcements: 341814940

[爱发电主页 / Support the author on Afdian](https://afdian.com/a/Stellarry)

## 使用约定 / Terms of use

本工具完全免费，仅限个人非商业使用。**严禁商用、转卖、收费代扫及乐土坐标交易。** 如果你是付费得到的，说明你被骗了。

This tool is free for personal, non-commercial use. **Commercial use, resale, paid surveys and trading paradise planet coordinates are prohibited.** If you paid for this tool, you were misled.

非商业/研究用途许可，仅供参考学习，禁止联机滥用、商业分发、破坏游戏公平。

Licensed for non-commercial study and research only. Online abuse, commercial distribution and any use that undermines fair play are prohibited.

《No Man's Sky》及相关名称归各自权利人所有。勘测器为个人制作的社区工具，与 Hello Games 无关联，未经官方认可。

*No Man’s Sky* and related names belong to their respective owners. Planet Surveyor is an independent community tool. It is neither affiliated with nor endorsed by Hello Games.

本项目源代码以 GNU AGPL-3.0 许可发布，详见 [LICENSE](LICENSE)。

The source code is licensed under GNU AGPL-3.0; see [LICENSE](LICENSE).

使用与滥用限制详见 [USE_NOICE.md](USE_NOICE.md)。

Usage and abuse restrictions are in [USE_NOICE.md](USE_NOICE.md).
