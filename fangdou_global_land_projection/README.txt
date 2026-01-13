方兜全球陆地投影 (Fangdou Global Land Projection)
=================================================

[中文介绍]
由网络人兜率研制，是参考EPSG:4326-WGS 84，将北美洲西端和东亚最东端分别向内按比例收缩，将亚非欧大陆向西平移，将南极洲缩小50%后向东北方向平移，将大洋洲西移，将格陵兰岛缩小50%，缩小的区域人类活动程度低，其它区域形状和面积均保持不变。本投影适合全球陆地要素展示。

需要介绍一下操作步骤：
1. 首先是找到EPSG:4326-WGS 84投影的全球国家行政边界数据（本软件包已在data目录下提供示例数据）。
2. 其次是运行 fangdou_global_vec_trans.py，输入全球国家行政边界数据，输出转换为方兜投影的geojson文件、png示意图和nc数据文件。
3. 接下来是查找netCDF格式的全球气象要素文件，比如全球某一天的气温最小值数据文件（本软件包已在data目录下提供示例数据）。
4. 然后运行 fangdou_global_raster_trans.py 程序，会输出兜率投影方式的全球气温最小值分布图片，png格式。

需要说明的是，本软件定义了一种名为方兜投影的全球陆地投影方案，提供了能将全球等经纬度投影的国家行政边界数据转换为方兜投影的边界数据；同时将netCDF格式的全球气温等气象要素转换为方兜投影的数据。

补充一下，本项目输入的样例数据中，矢量数据来自于 https://www.naturalearthdata.com；天气预报数据来自于欧洲数据预报中心，只用做技术测试，作者不对数据的正确性做评价。

本软件只供用于科研目的。

-------------------------------------------------

[English Introduction]
Developed by Netizen Doushuai, this projection is based on EPSG:4326-WGS 84. It proportionally shrinks the western end of North America and the easternmost end of East Asia inward, shifts the Afro-Eurasian continent westward, shrinks Antarctica by 50% and shifts it northeast, moves Oceania westward, and shrinks Greenland by 50%. The shrunk areas have low human activity, while the shape and area of other regions remain unchanged. This projection is suitable for displaying global land elements.

Operation Steps:
1. Find global administrative boundary data in EPSG:4326-WGS 84 projection (sample data is provided in the data directory).
2. Run `fangdou_global_vec_trans.py` to input the global administrative boundary data and output the GeoJSON file converted to Fangdou projection, a PNG schematic, and an NC data file.
3. Next, find a global meteorological element file in NetCDF format, such as a global minimum temperature data file for a certain day (sample data is provided in the data directory).
4. Then run the `fangdou_global_raster_trans.py` program, which will output a global minimum temperature distribution image in the Fangdou projection format, in PNG format.

Note:
This software defines a global land projection scheme called Fangdou Projection, providing the ability to convert global administrative boundary data in equal latitude and longitude projection to Fangdou projection boundary data; at the same time, it converts global temperature and other meteorological elements in NetCDF format to Fangdou projection data.

Supplement:
The vector data in the sample input of this project is sourced from https://www.naturalearthdata.com; the weather forecast data is sourced from the European Centre for Medium-Range Weather Forecasts (ECMWF). These are used solely for technical testing, and the author makes no judgment regarding the accuracy of the data.

This software is for research purposes only.
