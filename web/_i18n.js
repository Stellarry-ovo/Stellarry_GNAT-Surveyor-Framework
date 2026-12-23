/* Presentation-only translations. Never change record values or template rules. */
(() => {
  const dictionary = {
    "视频声音":"Video sound","静音":"Muted","有声":"Sound on",
    "透明主题文字颜色":"Transparent theme text color","透明主题文字色号":"Transparent theme text hex code",
    "透明主题强调色":"Transparent theme accent color","透明主题强调色色号":"Transparent theme accent hex code",
    "自定义主题":"Custom theme","编辑自定义主题":"Edit custom theme","全透明主题":"Transparent theme",
    "凹凸感强度":"Relief strength","同步调节受光边与背光边的对比":"Adjust highlight and shadow contrast",
    "页面背景":"Page background","卡片与面板":"Cards and panels","按钮":"Buttons","文字":"Text","强调色":"Accent",
    "卡片颜色 / 透明度":"Card color / opacity","按钮颜色 / 透明度":"Button color / opacity",
    "模糊效果":"Background blur","柔和":"Soft","强":"Strong","应用设置":"Apply",
    "自定义主题已应用":"Custom theme applied","透明主题样式已应用":"Transparent theme applied",
    "选择图片或视频":"Choose image or video","清除背景":"Clear background","未选择背景":"No background selected",
    "背景无法播放或显示，请检查文件位置和编码格式":"Check the background file location and codec.",
    "背景文件不可用，请重新选择图片或视频":"File unavailable. Choose another image or video.",
    "未选择背景时透出桌面；模糊效果仅作用于所选图片或视频。更换背景会保留模糊度和透明度。":"Without a background, the desktop shows through. Blur affects only the selected media. Changing files keeps your blur and opacity settings.",
    "分别设置页面、卡片、按钮、文字与强调色。此主题使用不透明颜色，调整时会即时预览。":"Preview solid colors for the page, cards, buttons, text and accents as you edit.",
    "导入旧勘测器数据库":"Import a previous survey database","旧勘测器文件夹":"Previous Surveyor folder",
    "只查找评分版本、筛选器和二筛分支匹配的旧库。收录和收藏直接合并到当前数据库，不覆盖已有记录，也不修改旧库。":"Only matching scoring and filter branches are listed. Records and favorites are merged directly into the current database without overwriting existing entries or modifying the source.",
    "正在导入数据库":"Database import in progress",
    "旧数据库完整性校验失败，已停止导入":"Import stopped because the source database failed its integrity check.",
    "收藏信息与坐标不匹配，已取消导入":"Import canceled because a favorite does not match its coordinates.",
    "匹配到的旧数据库":"Matching databases","先选择旧勘测器文件夹":"Choose a previous Surveyor folder first",
    "选择文件夹":"Choose folder","选择旧数据库":"Select database","重新查找":"Refresh list",
    "导入选中数据库":"Import selected","选择数据库并导入":"Import from file","未找到匹配数据库":"No matching database",
    "正在查找…":"Searching…","系统已开启减少动态效果，动画已暂停。":"System reduced motion is on. Animations are paused.",
    "收藏的星球":"Favorites","收藏此坐标":"Add to favorites","取消收藏":"Remove from favorites",
    "收藏夹为空，点击星球名称旁的星星即可收藏":"Select the star beside a planet name to add it here.",
    "导出为 PNG 图片":"Export PNG","导出为 Excel 表格":"Export Excel","导出已保存":"Export saved",
    "置顶窗口":"Always on top","取消置顶":"Unpin window","导入数据库":"Import database",
    "香草拿铁":"Vanilla latte","抹茶奶霜":"Matcha","蜜桃奶油":"Peach","蓝莓奶酪":"Blueberry",
    "海盐奶霜":"Sea salt","焦糖布丁":"Caramel","全透明":"Transparent","编辑全透明主题":"Edit transparent theme",
    "临时切换评分":"Switch preview score","停止勘测后点击切换类地／乐土评分，自动保存":"Stop surveying to switch scores. Changes are saved automatically.",
    "等级颜色":"Grade color","动画速度":"Animation speed","请先停止勘测和二次筛选":"Stop surveying and secondary filtering first.",
    "Stellarry_GNAT星球勘测器":"Stellarry_GNAT Planet Surveyor",
    "用户协议":"User agreement","星球勘测中枢":"Planet Surveyor",
    "非商业/研究用途许可，仅供参考学习，禁止联机滥用、商业分发、破坏游戏公平。":"Licensed for non-commercial study and research only. Online abuse, commercial distribution and any use that undermines fair play are prohibited.",
    "本工具完全免费；如果您是付费得到本工具，说明您已遭受欺骗。":"This tool is free. If you paid for it, you were misled.",
    "严禁商用、转卖、收费代扫及乐土坐标交易。不得冒充作者或移除署名。":"No commercial use, resale, paid surveys or trading paradise planet coordinates. Do not impersonate the author or remove credits.",
    "类地乐土评分标准 V2.0：狐狸与九月心。":"Earth-like and Paradise scoring criteria V2.0 by 狐狸与九月心.",
    "更新通知群：341814940":"Update announcements: 341814940",
    "我已确认并同意协议":"I agree to the terms",
    "请输入完整确认文本":"Type the confirmation phrase exactly as shown.",
    "协议确认已超时，程序即将关闭":"Time is up. The app will close.",
    "QQ群":"QQ groups","1群：884609884（如满请加2群、3群）":"Group 1: 884609884 (if full, join Group 2 or 3)",
    "2群：618088968":"Group 2: 618088968","3群：50056075":"Group 3: 50056075",
    "作者":"Author","重要数据提供":"Data contributed by","请在":"Within","秒内输入：":"seconds, type:",
    "确认并进入":"Accept and continue",
    "评分版本":"Scoring profile","删除评分版本":"Delete scoring profile","筛选器":"Filter","搜索筛选器":"Survey filter",
    "删除筛选器":"Delete filter","输入 12 位坐标":"Enter 12-digit coordinates","生成":"Preview",
    "初始化中":"Initializing","等待游戏":"Waiting for game","刷新界面":"Refresh","打开设置":"Open settings",
    "设置":"Settings","窗口控制":"Window controls","最小化":"Minimize","最大化或还原":"Maximize or restore",
    "关闭":"Close","勘测星球类别":"Planet categories","取消全选":"Deselect all","全选":"Select all",
    "星球类别":"Planet categories","搜索参数":"Survey parameters","周目数":"Galaxy","最低分":"Minimum score",
    "游戏状态":"Game status","等待检测":"Awaiting detection","开始勘测":"Start survey","暂停":"Pause","继续":"Resume",
    "停止":"Stop","Stellarry_GNAT 正在初始化…":"Stellarry_GNAT is initializing…",
    "数据库二次筛选":"Secondary filtering","二次筛选器":"Secondary filter","删除二次筛选器":"Delete secondary filter",
    "已勘测星系":"Surveyed systems","当前会话":"This session","已收录":"Archived","星球/秒":"planets/s",
    "勘测记录保存在 user_data 分库目录，重启后不会重复已勘测坐标。":"Survey records are stored in user_data. Previously surveyed coordinates are skipped after restarting.",
    "首页":"First","上一页":"Previous","下一页":"Next","星球列表分页":"Planet list pages",
    "跳转到指定页":"Go to page","跳转页码":"Page number",
    "星球详细信息":"Planet details","在独立窗口打开星球详细信息":"Open planet details in a separate window",
    "在独立窗口打开":"Open in a separate window",
    "使用扫描器地表坐标执行一次恢复点原生跳转；不会修改自动存档":"Write the target surface position and reload the restore point. Autosaves are not modified.",
    "传送至该坐标":"Teleport here","选择一颗星球查看完整档案":"Select a planet to view its details",
    "未查看结果会在列表左上角显示红点；打开详情后，仅清除当前一条提醒。":"Unread results have a red dot. Opening details marks only that record as read.",
    "星球评级":"Planet grades","等级栏设置":"Grade settings","已收录星球":"Archived planets","尚未查看":"Unread",
    "序号按当前评级独立排列":"Numbered within the selected grade","在独立窗口打开已收录星球":"Open archived planets in a separate window",
    "序号":"No.","分数":"Score","传送门坐标":"Portal address","星球上传":"Upload status","星球名字":"Planet name",
    "当前筛选条件下还没有收录结果":"No archived results match the current selection.",
    "调整界面与勘测偏好；传送前请选择与游戏当前载入一致的存档。":"Adjust display and survey preferences. Select the save currently loaded in the game before teleporting.",
    "设置分类":"Settings categories","外观与窗口":"Appearance","勘测与刷新":"Survey & refresh","游戏与存档":"Game & saves","关于":"About",
    "颜色模式":"Color theme","亮色模式":"Light","柔和浅色 · 天依蓝点缀":"Soft light colors · Tianyi blue",
    "暗色模式":"Dark","石墨灰色 · 初音绿点缀":"Graphite · Miku green","数据刷新":"Data refresh","数据刷新模式":"Refresh mode",
    "自动刷新":"Automatic","实时":"Live","手动刷新":"Manual","按需":"On demand","多线程加速":"Multithreading",
    "启用多线程":"Enable multithreading","关闭时使用单候选线程":"Uses one candidate worker when disabled.",
    "关闭主面板":"Close main window","关闭主面板时的行为":"When closing the main window",
    "每次询问":"Ask each time","关闭时选择去向":"Choose what happens on close","最小化到系统托盘":"Minimize to tray",
    "继续在后台运行":"Keep running in the background","直接退出":"Quit","结束程序与扫描":"Stop surveying and quit",
    "游戏连接与存档":"Game connection & saves","仅修改恢复点槽并调用游戏原生恢复点重载；不会修改自动存档。":"Only the restore point is modified and reloaded using the game's native action. Autosaves remain unchanged.",
    "游戏进程（PID）":"Game process (PID)","选择游戏进程":"Select game process","未选择进程 · 游戏功能不可用":"No process selected · game features disabled",
    "刷新进程":"Refresh processes","默认不连接任何游戏。请选择正确进程；选项显示 PID，路径会显示在此处。":"No game is selected by default. Choose the correct process; its PID appears in the option and full path below.",
    "尚未保存选择 · ":"Selection not saved · ","Steam 正式版":"Steam release","其他游戏实例":"Other game instance",
    "请先在设置中选择游戏进程（PID）":"Select a game process (PID) in Settings first.",
    "所选游戏进程尚未保存；请保存设置后使用":"The selected game process is not saved yet. Save Settings before using game features.",
    "游戏 NMS.exe":"Game NMS.exe","游戏 NMS.exe 路径":"Path to NMS.exe","浏览":"Browse",
    "启动游戏并载入存档后，勘测器会连接当前受支持的游戏版本。":"Start the game and load a save to connect to a supported game version.",
    "游戏版本校准":"Game compatibility calibration","尚未执行版本校准":"Not calibrated yet","自动校准游戏版本":"Calibrate game version",
    "校准完成":"Calibration complete","校准失败，请检查游戏进程和存档后重试":"Calibration failed. Check the game process and loaded save, then try again.",
    "Steam 存档目录":"Steam save folder","用于传送的游戏存档":"Save used for teleportation",
    "未选择存档 · 传送不可用":"No save selected · Teleport disabled","刷新列表":"Refresh list",
    "请选择与游戏当前载入相同的存档，并保存。切换游戏存档后也需更新此选择。":"Select the save currently loaded in the game, then save settings. Update this selection whenever you change saves.",
    "此目录未找到可用恢复点，请检查存档目录，并在游戏内创建恢复点。":"No restore point found. Check the folder and create a restore point in the game.",
    "读取失败 · 请刷新存档列表":"Read failed · Refresh the save list","正在读取存档…":"Reading saves…",
    "高级：手动恢复点坐标":"Advanced: manual restore-point coordinates","例如 22170CBAE1BC":"e.g. 22170CBAE1BC",
    "玩家 X":"Player X","玩家 Y":"Player Y","玩家 Z":"Player Z","读取当前恢复点":"Read restore point",
    "写入并重载恢复点":"Write and reload restore point","恢复点与自动存档是两个独立槽位，本功能只操作恢复点。":"Restore points and autosaves are separate. This feature only modifies the restore point.",
    "项目署名":"Credits","自动同步界面数据":"Synchronize display data automatically","保存并完成":"Save and close",
    "可设置 2–10 个等级；最低分须从高到低排列。":"Set 2–10 grades, with minimum scores in descending order.",
    "＋ 添加等级":"＋ Add grade","保存并应用":"Save and apply","取消关闭":"Cancel",
    "请选择让勘测器继续在后台运行，还是直接退出程序。":"Keep the surveyor running in the background, or quit?",
    "保留当前任务与数据写入":"Keep tasks and database writes running","安全停止任务并关闭程序":"Stop tasks safely and quit",
    "游戏资源预览":"Game resource preview","界面语言":"Interface language","设置已保存":"Settings saved",
    "请先在设置中选择游戏存档并保存":"Select a game save in Settings and save your changes first.",
    "正在读取存档列表，请稍候再保存":"Reading saves. Please wait before saving.",
    "该功能未通过版本校准":"This feature did not pass compatibility checks.",
    "连接异常":"Connection error","游戏已连接 · 评分数据未就绪":"Connected · Scoring data unavailable",
    "游戏已连接":"Game connected","开始时检测":"Checked when starting","返回资源列表":"Back to resource list",
    "生成完整信息":"Generate full details","校准上传状态":"Refresh upload status","未上传":"Not uploaded",
    "已上传":"Uploaded","未确认":"Unconfirmed","复制":"Copy","粘贴":"Paste","剪切":"Cut","全选":"Select all",
    "删除":"Delete","取消":"Cancel","确定":"Confirm","撤销":"Undo","重做":"Redo",
    "删除该星球数据":"Delete this planet","删除该等级所有数据":"Delete all records in this grade",
    "基础信息":"Basic information","天空":"Sky","海洋":"Ocean","生物":"Fauna","植物":"Flora",
    "地形":"Terrain","颜色":"Colors","评分详情":"Score breakdown","评分色卡":"Scoring colors",
    "树木类型":"Tree type","草地类型":"Grass type","主要动物":"Primary fauna","原生动物角色":"Native fauna",
    "查看外观":"View appearance","无海":"No ocean","无动物":"No fauna","未知":"Unknown","无":"None",
    "标A":"Standard A","标B":"Standard B","遗迹":"Ruins","泡泡":"Bubbles","浮岛":"Floating islands",
    "浮花":"Floating flowers","巨树":"Giant trees","海花":"Sea flowers","稀蘑":"Sparse mushrooms",
    "繁蘑":"Dense mushrooms","石头":"Rocks","故障":"Glitched","寄生":"Infested","沼泽":"Swamp","丛林":"Jungle",
    "通用（无筛选条件）":"Universal (no conditions)","＋ 导入评分版本":"＋ Import scoring profile",
    "＋ 导入筛选器":"＋ Import filter","＋ 导入二次筛选器":"＋ Import secondary filter",
    "未选择二次筛选器":"No secondary filter selected","游戏内部版本":"Game internal version",
    "Steam 构建":"Steam build","勘测":"Survey","完整预览":"Full preview","上传状态":"Upload status",
    "恢复点传送":"Restore-point teleport","通过":"Passed","未通过":"Failed",
    "删除数据库记录":"Delete database records","确认删除":"Confirm deletion",
    "仅删除当前数据库、对应周目的记录。删除后可再次勘测；此操作不可撤销。":"Only records in the current database and galaxy will be deleted. Deleted coordinates can be surveyed again. This cannot be undone.",
    "请先停止任务并等待写入收尾，再删除数据":"Stop the task and wait for writes to finish before deleting records.",
    "请求失败":"Request failed","异常":"Error","已暂停":"Paused","勘测中":"Surveying","待机":"Idle",
    "刷新界面 · 手动模式":"Refresh · Manual mode","立即刷新界面":"Refresh now",
    "后台持续勘测 · 按需同步界面":"Surveying continues; refresh the display on demand",
    "＋ 导入评分版本…":"＋ Import scoring profile…","＋ 导入筛选器…":"＋ Import filter…",
    "模板已导入":"Template imported","模板已删除":"Template deleted","查看游戏资源外观":"View game resource appearance",
    "其他信息":"Other information","该模型预览尚未构建":"No preview is available for this model",
    "未命名资源":"Unnamed resource","没有可展示的资源":"No resources to display","未评分":"Not scored",
    "临时坐标预览":"Temporary coordinate preview",
    "仅在当前详情面板显示，不会加入评级、已收录列表或数据库。":"Displayed in this panel only; not added to grades, archived results or the database.",
    "在线发现服务":"Discovery service","星球上传状态":"Planet upload status","周目":"Galaxy",
    "星球序号":"Planet number","评级":"Grade","星球大小":"Planet size","空间位置":"Position","类别":"Category",
    "资源外观":"Resource appearance","校准中…":"Calibrating…",
    "游戏尚未确认该星球的上传状态；未将查询成功视为上传":"The game has not confirmed this planet's upload status. A successful query does not mean it is uploaded.",
    "已同步游戏中的星球上传状态":"Upload status refreshed from the game",
    "请先停止当前勘测任务":"Stop the current survey first.",
    "当前记录缺少有效的 12 位坐标":"This record has no valid 12-digit address.",
    "正在生成坐标预览，请稍候":"A coordinate preview is already loading. Please wait.",
    "转到坐标预览…":"Opening coordinate preview…","已从星球档案填入坐标，请确认后写入并重载恢复点":"Coordinates filled from the planet record. Check them before writing and reloading.",
    "请先停止当前勘测任务，再执行坐标传送":"Stop surveying before teleporting.",
    "当前星球的传送门坐标无效":"The planet's portal address is invalid.",
    "正在生成目标位置…":"Preparing destination…","已提交恢复点重载":"Restore-point reload requested",
    "传送失败 · 重试":"Teleport failed · Retry","开始勘测时自动确定安全线程数":"Worker count is determined when surveying starts.",
    "下次开始勘测时自动确定安全线程数":"Worker count will be determined at the next survey.",
    "尚无结果":"No results yet","勘测已暂停":"Survey paused","正在从游戏中勘测星球信息":"Surveying planet information from the game",
    "请启动游戏并载入存档后开始勘测":"Start the game and load a save before surveying.",
    "已开始勘测":"Survey started","勘测已停止":"Survey stopped","多线程加速已开启":"Multithreading enabled",
    "多线程加速已关闭":"Multithreading disabled","已读取当前恢复点":"Restore point read",
    "正在写入并请求游戏重载恢复点…":"Writing and requesting a restore-point reload…",
    "游戏已消费恢复点重载请求":"The game accepted the restore-point reload request.",
    "正在校准，请保持游戏已载入存档":"Calibrating. Keep the game running with a save loaded.",
    "请输入 12 位十六进制坐标":"Enter a 12-digit hexadecimal address.",
    "已从当前游戏生成预览 · 未写入数据库":"Preview generated from the game · Not saved to the database",
    "该评分版本没有可用的筛选器":"No filter is available for this scoring profile.",
    "至少保留两个等级":"Keep at least two grades.","最多只能设置十个等级":"A maximum of ten grades is allowed.",
    "等级栏已更新":"Grades updated","选择二次筛选器":"Select secondary filter",
    "开始二次筛选":"Start secondary filter","对一次筛选数据库执行二次筛选":"Apply secondary filtering to the primary database",
    "星球名称":"Planet name","星系名称":"System name","星系团名称":"Galaxy name","星球种子":"Planet seed","星系种子":"System seed",
    "星系内星球槽位":"Planet slot","生态":"Biome","生态子型":"Biome subtype","星球描述分类":"Planet classification",
    "世界类型":"World type","星球体型":"Planet size","天体关系":"Body type","所属行星":"Parent planet","拥有卫星":"Moons",
    "真卫星评分条件":"True-moon scoring condition","满足":"Met","生成上下文":"Generation context","原生生成批次":"Native generation batch",
    "大气层类型":"Atmosphere type","建筑密度":"Building density","天空、天气与护卫":"Sky, weather & sentinels",
    "天气":"Weather","天气描述":"Weather description","天气生成族":"Weather family","天气强度":"Weather intensity",
    "极端":"Extreme","常规":"Normal","风暴":"Storms","有":"Present","护卫":"Sentinels","各难度护卫等级":"Sentinel levels by difficulty",
    "护卫描述":"Sentinel description","彩虹":"Rainbow","画面滤镜":"Screen filter","风暴画面滤镜":"Storm screen filter",
    "被动环境危害":"Passive environmental hazards","白天天空":"Day sky","黄昏天空":"Dusk sky","夜空":"Night sky",
    "地平线色":"Horizon color","雾色":"Fog color","高空雾色":"High-altitude fog","云层色":"Cloud color",
    "宇宙背景":"Space background","宇宙背景色表":"Space palette","常见色表":"Common palette","稀有色表":"Rare palette",
    "宇宙背景色表索引":"Space palette index","宇宙主色":"Space color","宇宙云色":"Space cloud color",
    "宇宙底部颜色":"Space bottom color","星系图背景色":"Galaxy map background","宇宙光照色":"Space lighting",
    "水体渲染配置":"Water rendering preset","水体参数来源":"Water parameter source","当前游戏 WATERCOLOURS 原生记录":"Current game WATERCOLOURS record",
    "水体预设选择权重":"Water preset selection weight","焦散颜色":"Caustics color","水体发光颜色":"Water emission color",
    "泡沫颜色":"Foam color","泡沫发光色相":"Foam emission hue","散射颜色":"Scattering color","透射颜色":"Transmission color",
    "最小散射距离":"Minimum scattering distance","最大散射距离":"Maximum scattering distance",
    "最小透射距离":"Minimum transmission distance","最大透射距离":"Maximum transmission distance",
    "次表面增强":"Subsurface boost","表面吸收倍率":"Surface absorption multiplier","海水主色":"Water color",
    "深水生物光主色":"Deep-water bioluminescence","海水深度":"Sea depth","高水位":"High water level",
    "海洋生成比例":"Ocean frequency","高水位生成比例":"Deep-water frequency","浑浊度":"Murkiness",
    "海面水晶":"Sea crystals","水下群落对象表":"Underwater object list","水体发光":"Water emission",
    "泡沫／海岸发光":"Foam / coast emission","原生泡沫发光色":"Native foam emission color","强制生成大陆":"Force continents",
    "地表与植被":"Surface & vegetation","地表对象表":"Surface object list","生态对象源":"Biome object source",
    "星球资源":"Planet resources","资源丰度":"Resource abundance","常见资源":"Common resource","罕见资源":"Uncommon resource",
    "稀有资源":"Rare resource","额外资源提示":"Additional resources","植物丰度":"Flora abundance",
    "草地颜色":"Grass color","草地副色":"Secondary grass color","草地外观":"Grass appearance","发光草":"Glowing grass",
    "树叶颜色":"Leaf color","沙滩颜色":"Sand color","可回收废料":"Salvageable scrap","洞穴生成":"Caves",
    "浮空岛":"Floating islands","大型蘑菇植被":"Large mushroom vegetation","评分摘要":"Score summary",
    "收录筛选器":"Archive filter","已确认评分事实":"Verified scoring facts","起始分":"Base score",
    "低警戒":"Low alert","普通警戒":"Normal alert","高警戒／主动攻击":"High alert / aggressive","腐化":"Corrupted",
    "未命中加分等级":"No scoring tier matched","天色与雾色":"Sky & fog colors","满分":"Full points","部分分":"Partial points",
    "未命中评分色":"No scoring color matched","草色":"Grass color","符合评分标准":"Meets scoring criteria",
    "不符合评分标准":"Does not meet scoring criteria","水色":"Water color","未命中加分色":"No bonus color matched",
    "泰坦蠕虫":"Titan worm","骨龙":"Bone dragon","卫星":"Moon","真卫星":"True moon","未命中加分地形":"No bonus terrain matched",
    "普通动物":"Regular fauna","邪恶虫群":"Vile brood","树木评分":"Tree score","无树补偿":"Treeless compensation",
    "未命中树木分":"No tree points matched","常驻彩虹":"Persistent rainbow","行星环":"Planetary rings",
    "发光海岸":"Glowing coast","沙滩":"Sand","浅色":"Light","黑沙":"Black sand","未命中评分沙色":"No scoring sand color matched",
    "飞行蠕虫（含眼型）":"Flying worm (including eye type)","大型":"Large","中型":"Medium","小型":"Small",
    "类地（Lush）":"Lush","繁茂":"Lush","剧毒":"Toxic","灼热":"Scorched","辐射":"Radioactive",
    "冰冻":"Frozen","荒芜":"Barren","死亡":"Dead","怪异":"Exotic","熔岩":"Volcanic","水世界":"Water world","气态巨星":"Gas giant",
    "大型星球":"Large planet","中型星球":"Medium planet","小型星球":"Small planet","巨型星球":"Giant planet",
    "黄星":"Yellow star","绿星":"Green star","蓝星":"Blue star","红星":"Red star","紫星":"Purple star",
    "晴朗":"Clear","沙尘":"Dusty","湿润":"Humid","降雪":"Snowy","常驻":"Persistent","偶尔":"Occasional",
    "仅风暴":"Storms only","常亮":"Constant","脉冲":"Pulsing","仅夜间":"Night only","无大气层":"No atmosphere",
    "正常大气层":"Normal atmosphere","稀少":"Sparse","中等":"Moderate","丰富":"Abundant","较少":"Low",
    "Lush 树木图鉴":"Lush tree catalogue","树木":"Trees","生物与事件":"Creatures & events",
    "动物丰度":"Fauna abundance","特殊动物存在":"Special fauna present","三角龙信号":"Triceratops signal",
    "虫族信号":"Insect signal","怪异生物信号":"Exotic creature signal","原生生物生成表":"Creature spawn list",
    "普通泰坦蠕虫":"Regular titan worm","泰坦蠕虫事件":"Titan worm event","飞天蠕虫":"Flying worm",
    "星系":"Star system","恒星类型":"Star type","行星/巨行星数":"Planets / giant planets","卫星数":"Moon count",
    "主星球数":"Primary planet count","Prime 生成批次天体数":"Prime batch body count","星系状态":"System status",
    "主导种族":"Dominant race","经济类型":"Economy type","经济等级":"Economy tier","冲突等级":"Conflict level",
    "恒星数量":"Star count","当前游戏上下文恒星数量":"Current context star count","恒星数量证据":"Star count evidence",
    "星系画面滤镜":"System screen filter","海盗星系":"Outlaw system","废弃星系上下文":"Abandoned system context",
    "空星系上下文":"Empty system context","气态巨星系统上下文":"Gas giant context","星球居住种族":"Planet inhabitants",
    "窗口正在退出":"The window is closing","前端初始化超时":"Interface initialization timed out","刷新":"Refresh",
    "怪异水晶生物":"Exotic crystal creature","三角龙":"Triceratops","钻地生物":"Burrowing creature","新等级":"New grade",
    "界面语言无效":"Invalid interface language","游戏没有及时返回结果":"The game did not return a result in time",
    "正在核对当前游戏版本、勘测功能与恢复点传送":"Checking the game version, survey features and restore-point teleportation",
    "所需函数或偏移未通过唯一匹配检查":"Required functions or offsets could not be uniquely verified",
    "目标星球基础信息所需函数未通过检查":"Required planet information functions did not pass verification",
    "上传状态查询调用关系或数据偏移不匹配":"Upload-status query layout does not match this game version"
  };
  let language = "zh-CN";
  try { language = localStorage.getItem("surveyor-language") === "en" ? "en" : "zh-CN"; } catch {}
  if (window.surveyorInitialLanguage) language = window.surveyorInitialLanguage === "en" ? "en" : "zh-CN";
  const originals = new WeakMap();
  const attributes = new WeakMap();
  const normalize = text => text.replace(/\s+/g, " ").trim();
  function translate(text) {
    if (language !== "en" || !text) return text;
    const normalized = normalize(text);
    if (dictionary[normalized]) return text.replace(text.trim(), dictionary[normalized]);
    if (normalized.includes("项版本兼容检查、字段完整性检查")) {
      let result = text.replace(/：已通过 (\d+) 项版本兼容检查、字段完整性检查与双次结果一致性复核；/,
        ": Passed $1 compatibility checks, field completeness checks and two-result consistency checks; ");
      for (const key of ["所需函数或偏移未通过唯一匹配检查","目标星球基础信息所需函数未通过检查","上传状态查询调用关系或数据偏移不匹配","恢复点传送","完整预览","上传状态","勘测"]) {
        result = result.split(key).join(dictionary[key]);
      }
      return result.replace(/：通过/g, ": Passed").replace(/：已禁用（/g, ": Disabled (").replace(/）/g, ")")
        .replace(/游戏内部版本 (\d+)/g, "Game internal version $1").replace(/Steam 构建 (\d+)/g, "Steam build $1").replace(/；/g, "; ");
    }
    return text
      .replace(/^正在导入数据库 (\d+)%$/, "Importing database $1%")
      .replace(/^新增 (\d+) 条，跳过 (\d+) 条，新增收藏 (\d+) 条/, "Added $1, skipped $2, added $3 favorites")
      .replace(/^当前数据库：/m, "Current database: ")
      .replace(/^正在传送至第 (\d+) 周目 ([0-9A-F]{12})；游戏将自动执行一次恢复点重载$/, "Teleporting to galaxy $1, $2; the game will reload the restore point")
      .replace(/^已写入 ([0-9A-F]{12}) 恢复点并提交原生重载(.*?)；请等待载入并确认落点，自动存档未修改$/, "Restore point updated to $1; native reload requested$2. Wait for loading and verify arrival. Autosave unchanged")
      .replace(/^已处理 (\d+)，保留 (\d+)$/, "Processed $1, kept $2")
      .replace(/未命名存档 (\d+)/g, "Unnamed save $1")
      .replace(/ · 存档 (\d+)/g, " · Save $1")
      .replace(/（无法读取）/g, " (unreadable)")
      .replace(/第 (\d+) 周目/g, "Galaxy $1")
      .replace(/游戏内部版本 (\d+)/g, "Game internal version $1")
      .replace(/Steam 构建 (\d+)/g, "Steam build $1")
      .replace(/已删除 (\d+) 条记录 · 相关坐标可再次勘测/g, "Deleted $1 records · These coordinates can be surveyed again")
      .replace(/Lush 树木 (\d+)/g, "Lush tree $1")
      .replace(/ · 尚无结果/g, " · No results yet")
      .replace(/^临时 · /, "Temporary · ")
      .replace(/ · 等待游戏/g, " · Waiting for game");
  }
  function render(root = document.body) {
    if (!root) return;
    observer.disconnect();
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      if (node.parentElement?.closest("script,style,textarea,[data-no-translate]")) continue;
      let state = originals.get(node);
      if (!state || node.data !== state.rendered) state = { source: node.data };
      state.rendered = translate(state.source);
      if (node.data !== state.rendered) node.data = state.rendered;
      originals.set(node, state);
    }
    for (const element of [root, ...root.querySelectorAll("[title],[placeholder],[aria-label]")]) {
      if (element.closest("[data-no-translate]")) continue;
      let state = attributes.get(element) || {};
      for (const name of ["title","placeholder","aria-label"]) {
        if (!element.hasAttribute(name)) continue;
        const value = element.getAttribute(name);
        if (!state[name] || value !== state[name].rendered) state[name] = {source:value};
        state[name].rendered = translate(state[name].source);
        if (value !== state[name].rendered) element.setAttribute(name, state[name].rendered);
      }
      attributes.set(element,state);
    }
    observer.observe(document.body, {subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:["title","placeholder","aria-label"]});
  }
  let scheduled = false;
  const pending = new Set();
  const observer = new MutationObserver(records => {
    for (const record of records) {
      const target = record.target.nodeType === Node.TEXT_NODE ? record.target.parentElement : record.target;
      if (target) pending.add(target);
    }
    if (scheduled) return;
    scheduled = true;
    queueMicrotask(() => {
      scheduled = false;
      const roots = [...pending].filter(root => root.isConnected);
      pending.clear();
      for (const root of roots) {
        if (!roots.some(parent => parent !== root && parent.contains(root))) render(root);
      }
    });
  });
  function setLanguage(value, persist = true) {
    language = value === "en" ? "en" : "zh-CN";
    document.documentElement.lang = language;
    document.documentElement.dataset.language = language;
    if (persist) try { localStorage.setItem("surveyor-language",language); } catch {}
    const select = document.querySelector("#languageSelect");
    if (select) { select.value = language; select.dispatchEvent(new Event("styled-select-sync")); }
    document.title = language === "en" ? "Stellarry_GNAT Planet Surveyor" : "Stellarry_GNAT星球勘测器";
    render();
    window.__TAURI__?.core?.invoke("desktop_action", {action:"setLanguage",value:language}).catch(console.error);
    window.dispatchEvent(new CustomEvent("surveyor-language-changed", {detail:language}));
  }
  function sourceText(element) {
    if (!element) return "";
    return [...element.childNodes].map(node => node.nodeType === Node.TEXT_NODE
      ? (originals.get(node)?.source ?? node.data) : sourceText(node)).join("");
  }
  window.surveyorI18n = {translate,setLanguage,sourceText,get language(){return language;},dictionary};
  window.addEventListener("storage",event => {
    if (event.key === "surveyor-language") setLanguage(event.newValue,false);
  });
  document.addEventListener("DOMContentLoaded",() => setLanguage(language,false));
})();
