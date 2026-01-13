import geopandas as gpd
import pandas as pd
import numpy as np
from shapely import affinity
from shapely.geometry import LineString, box, Polygon
from shapely.ops import unary_union
import matplotlib.pyplot as plt
import warnings
import xarray as xr
import rasterio.features
from rasterio.transform import from_origin
import os

warnings.filterwarnings('ignore')

# Configuration
DATA_DIR = "./data"
OUTPUT_DIR = "./output"

INPUT_COUNTRIES = os.path.join(DATA_DIR, "world_countries.geojson")
INPUT_MARITIME = os.path.join(DATA_DIR, "maritime_lines.geojson")

OUTPUT_GEOJSON = os.path.join(OUTPUT_DIR, "fangdou_world.geojson")
OUTPUT_IMG = os.path.join(OUTPUT_DIR, "fangdou_projection_demo.png")
OUTPUT_NC = os.path.join(OUTPUT_DIR, "fangdou_grid.nc")
GRID_STEP = 10  # degrees

# Ensure output directory exists
os.makedirs(OUTPUT_DIR, exist_ok=True)

def create_grid(bbox, step=10):
    xmin, ymin, xmax, ymax = bbox
    lines = []
    # Vertical
    for x in np.arange(np.floor(xmin), np.ceil(xmax)+step, step):
        lines.append(LineString([(x, ymin), (x, ymax)]))
    # Horizontal
    for y in np.arange(np.floor(ymin), np.ceil(ymax)+step, step):
        lines.append(LineString([(xmin, y), (xmax, y)]))
    return gpd.GeoDataFrame(geometry=lines, crs="EPSG:4326")

def get_grid_in_poly(poly, grid_gdf):
    # Filter grid by bounds first
    xmin, ymin, xmax, ymax = poly.bounds
    sub_grid = grid_gdf.cx[xmin:xmax, ymin:ymax].copy()
    if sub_grid.empty:
        return sub_grid
    
    # Intersection
    try:
        clipped = sub_grid.intersection(poly)
        clipped = clipped[~clipped.is_empty]
        return gpd.GeoDataFrame(geometry=clipped, crs=grid_gdf.crs)
    except Exception as e:
        print(f"Error clipping grid: {e}")
        return gpd.GeoDataFrame(geometry=[], crs=grid_gdf.crs)

def transform_geom_and_grid(gdf_subset, grid_gdf, transform_func, *args, **kwargs):
    # 1. Get combined geometry for clipping
    # Handle both GDF and Series
    if isinstance(gdf_subset, gpd.GeoDataFrame):
        geoms = gdf_subset.geometry
    else:
        geoms = gdf_subset
        
    union_geom = unary_union(geoms)
    
    # 2. Get grid inside this geometry
    local_grid = get_grid_in_poly(union_geom, grid_gdf)
    
    # 3. Apply transform to both
    # Apply to geometry column if it's a GDF
    if isinstance(gdf_subset, gpd.GeoDataFrame):
        new_geoms = gdf_subset.geometry.apply(lambda g: transform_func(g, *args, **kwargs))
        result_gdf = gdf_subset.copy()
        result_gdf.geometry = new_geoms
    else:
        # It's a Series or list
        new_geoms = geoms.apply(lambda g: transform_func(g, *args, **kwargs))
        result_gdf = gpd.GeoDataFrame(geometry=new_geoms, crs=grid_gdf.crs) # Lost attributes if Series
    
    if not local_grid.empty:
        new_grid_geoms = local_grid.geometry.apply(lambda g: transform_func(g, *args, **kwargs))
        local_grid.geometry = new_grid_geoms
    
    return result_gdf, local_grid

def get_large_geoms(gdf, min_area=0.1):
    # Explode MultiPolygons to Polygons
    exploded = gdf.explode(index_parts=False)
    # Filter by area (approx 0.1 sq deg ~ 1000 km2)
    large = exploded[exploded.geometry.area > min_area]
    return unary_union(large.geometry)

def generate_nc_grid(blocks, output_path):
    print(f"Generating grid for {output_path}...")
    
    # Target grid definition
    lon_min, lon_max = -155, 130
    lat_min, lat_max = -58, 85
    res = 0.05
    
    width = int(round((lon_max - lon_min) / res))
    height = int(round((lat_max - lat_min) / res))
    
    print(f"Grid size: {width} x {height}")
    
    # Create coordinate arrays (centers)
    lons = np.linspace(lon_min + res/2, lon_max - res/2, width)
    lats = np.linspace(lat_max - res/2, lat_min + res/2, height) # Top-down for rasterio
    
    transform = from_origin(lon_min, lat_max, res, res)
    
    # Initialize result arrays (NaN)
    lon_orig = np.full((height, width), np.nan)
    lat_orig = np.full((height, width), np.nan)
    
    # Create meshgrid for vectorized calculation
    X_out, Y_out = np.meshgrid(lons, lats)
    
    # Process blocks
    for block in blocks:
        geom = block['geom']
        btype = block['type']
        params = block.get('params', {})
        
        if geom.empty:
            continue
            
        # Rasterize to get mask
        shapes = [(g, 1) for g in geom.geometry if not g.is_empty]
        if not shapes:
            continue
            
        mask = rasterio.features.rasterize(
            shapes,
            out_shape=(height, width),
            transform=transform,
            all_touched=False
        )
        
        indices = np.where(mask == 1)
        if len(indices[0]) == 0:
            continue
            
        x_coords = X_out[indices]
        y_coords = Y_out[indices]
        
        # Apply inverse transform
        x_in, y_in = x_coords, y_coords # Default identity
        
        if btype == 'translate':
            dx, dy = params['dx'], params['dy']
            x_in = x_coords - dx
            y_in = y_coords - dy
            
        elif btype == 'scale_x':
            ox, oy = params['origin']
            xfact = params['xfact']
            x_in = (x_coords - ox) / xfact + ox
            
        elif btype == 'translate_scale_x':
            dx, dy = params['dx'], params['dy']
            ox, oy = params['origin']
            xfact = params['xfact']
            
            x_prime = x_coords - dx
            y_in = y_coords - dy
            x_in = (x_prime - ox) / xfact + ox
            
        elif btype == 'translate_scale_xy':
            dx, dy = params['dx'], params['dy']
            ox, oy = params['origin']
            xfact = params['xfact']
            yfact = params['yfact']
            
            x_prime = x_coords - dx
            y_prime = y_coords - dy
            
            x_in = (x_prime - ox) / xfact + ox
            y_in = (y_prime - oy) / yfact + oy
            
        # Normalize Longitude (-180 to 180)
        x_in = (x_in + 180) % 360 - 180
        
        lon_orig[indices] = x_in
        lat_orig[indices] = y_in
        
    # Create Dataset
    ds = xr.Dataset(
        data_vars={
            'lon_orig': (('lat', 'lon'), lon_orig),
            'lat_orig': (('lat', 'lon'), lat_orig),
        },
        coords={
            'lon': lons,
            'lat': lats
        }
    )
    
    ds.attrs['description'] = 'Original EPSG:4326 coordinates for the Fangdou projection grid'
    
    ds.to_netcdf(output_path)
    print("NetCDF saved.")

def main():
    print("Loading data...")
    if not os.path.exists(INPUT_COUNTRIES):
        print(f"Error: {INPUT_COUNTRIES} not found.")
        return

    gdf = gpd.read_file(INPUT_COUNTRIES)
    
    # Load Maritime Lines
    maritime = gpd.GeoDataFrame(columns=['geometry'], crs=gdf.crs)
    if os.path.exists(INPUT_MARITIME):
        try:
            maritime = gpd.read_file(INPUT_MARITIME)
            print(f"Loaded {len(maritime)} maritime lines.")
        except Exception as e:
            print(f"Warning: Could not load maritime lines: {e}")
    
    # Create global grid
    print("Creating grid...")
    global_grid = create_grid((-180, -90, 180, 90), GRID_STEP)
    
    # Transformation Registry
    blocks = []
    
    # --- 1. Identify Regions ---
    print("Identifying regions...")
    
    greenland = gdf[gdf['ADMIN'] == 'Greenland']
    na = gdf[(gdf['CONTINENT'] == 'North America') & (gdf['ADMIN'] != 'Greenland')]
    sa = gdf[gdf['CONTINENT'] == 'South America']
    americas = pd.concat([na, sa])
    asia = gdf[gdf['CONTINENT'] == 'Asia']
    europe = gdf[gdf['CONTINENT'] == 'Europe']
    russia = gdf[gdf['ADMIN'] == 'Russia']
    iceland = gdf[gdf['ADMIN'] == 'Iceland']
    
    europe_rest = europe[(europe['ADMIN'] != 'Russia') & (europe['ADMIN'] != 'Iceland')]
    asia_rest = asia[asia['ADMIN'] != 'Russia']
    asia_squeeze_group = pd.concat([asia_rest, russia])
    
    australia = gdf[gdf['ADMIN'] == 'Australia']
    nz = gdf[gdf['ADMIN'] == 'New Zealand']
    
    processed_indices = pd.concat([greenland, na, sa, europe_rest, asia_squeeze_group, australia, nz, iceland]).index
    rest = gdf[~gdf.index.isin(processed_indices)]
    
    # --- 2. Transformations ---
    
    # A. Squeeze Americas (West of -130 only)
    print("Squeezing Americas (West of 130W)...")
    americas_combined = pd.concat([na, sa])
    
    west_box_am = box(-180, -90, -130, 90)
    east_box_am = box(-130, -90, 180, 90)
    
    am_west = americas_combined.copy()
    am_west.geometry = americas_combined.geometry.intersection(west_box_am)
    am_west = am_west[~am_west.is_empty]
    
    am_east = americas_combined.copy()
    am_east.geometry = americas_combined.geometry.intersection(east_box_am)
    am_east = am_east[~am_east.is_empty]
    
    am_east_geom, am_east_grid = transform_geom_and_grid(am_east, global_grid, lambda x: x)
    blocks.append({'geom': am_east_geom, 'type': 'identity'})
    
    if not am_west.empty:
        aw_bounds = am_west.total_bounds
        aw_cent_y = (aw_bounds[1] + aw_bounds[3]) / 2
        
        am_west_squeezed, am_west_grid = transform_geom_and_grid(
            am_west, global_grid,
            affinity.scale, xfact=0.5, yfact=1.0, origin=(-130, aw_cent_y)
        )
        blocks.append({'geom': am_west_squeezed, 'type': 'scale_x', 'params': {'xfact': 0.5, 'origin': (-130, aw_cent_y)}})
    else:
        am_west_squeezed = am_west
        am_west_grid = gpd.GeoDataFrame(geometry=[], crs=global_grid.crs)
        
    americas_squeezed = pd.concat([am_east_geom, am_west_squeezed])
    americas_grid = pd.concat([am_east_grid, am_west_grid])
    americas_union = unary_union(americas_squeezed.geometry)
    
    # B. Processing Asia and Russia
    print("Processing Asia and Russia...")
    asia_rest_geom, asia_rest_grid = transform_geom_and_grid(asia_rest, global_grid, lambda x: x)
    
    chukotka_box = box(-180, -90, -10, 90)
    main_box = box(-10, -90, 140, 90)
    east_box = box(140, -90, 180, 90)
    
    r_chukotka = russia.copy()
    r_chukotka.geometry = russia.geometry.intersection(chukotka_box)
    r_chukotka = r_chukotka[~r_chukotka.is_empty]
    
    r_main = russia.copy()
    r_main.geometry = russia.geometry.intersection(main_box)
    r_main = r_main[~r_main.is_empty]
    
    r_east = russia.copy()
    r_east.geometry = russia.geometry.intersection(east_box)
    r_east = r_east[~r_east.is_empty]
    
    r_west_geom, r_west_grid = transform_geom_and_grid(r_main, global_grid, lambda x: x)
    
    print("Squeezing Russia East (including moved Chukotka)...")
    if not r_chukotka.empty:
        r_chukotka_shifted_geom = r_chukotka.geometry.translate(xoff=360)
        _, r_chukotka_grid = transform_geom_and_grid(r_chukotka, global_grid, lambda x: x)
        r_chukotka_shifted_grid = r_chukotka_grid.geometry.translate(xoff=360)
        
        r_chukotka_shifted = gpd.GeoDataFrame(r_chukotka.drop(columns='geometry'), geometry=r_chukotka_shifted_geom, crs=russia.crs)
        r_chukotka_shifted_grid_gdf = gpd.GeoDataFrame(geometry=r_chukotka_shifted_grid, crs=global_grid.crs)
    else:
        r_chukotka_shifted = gpd.GeoDataFrame(columns=russia.columns, crs=russia.crs)
        r_chukotka_shifted_grid_gdf = gpd.GeoDataFrame(columns=global_grid.columns, crs=global_grid.crs)
        
    r_extended_east = pd.concat([r_east, r_chukotka_shifted])
    _, r_east_grid_orig = transform_geom_and_grid(r_east, global_grid, lambda x: x)
    r_extended_east_grid = pd.concat([r_east_grid_orig, r_chukotka_shifted_grid_gdf])
    
    re_cent_y = 0
    if not r_extended_east.empty:
        re_bounds = r_extended_east.total_bounds
        re_cent_y = (re_bounds[1] + re_bounds[3]) / 2
        r_east_squeezed, r_east_grid = transform_geom_and_grid(
            r_extended_east, r_extended_east_grid,
            affinity.scale, xfact=0.5, yfact=1.0, origin=(140, re_cent_y)
        )
    else:
        r_east_squeezed = r_extended_east
        r_east_grid = gpd.GeoDataFrame(geometry=[], crs=global_grid.crs)

    europe_geom, europe_grid = transform_geom_and_grid(europe_rest, global_grid, lambda x: x)
    
    eurasia_squeezed = pd.concat([europe_geom, asia_rest_geom, r_west_geom, r_east_squeezed])
    eurasia_grid_combined = pd.concat([europe_grid, asia_rest_grid, r_west_grid, r_east_grid])
    
    # C. Move Greenland
    print("Processing Greenland...")
    gl_centroid = unary_union(greenland.geometry).centroid
    greenland_scaled, gl_grid = transform_geom_and_grid(
        greenland, global_grid,
        affinity.scale, xfact=0.5, yfact=0.5, origin=gl_centroid
    )
    
    canada_squeezed = americas_squeezed[americas_squeezed['ADMIN'] == 'Canada']
    if canada_squeezed.empty:
        canada_target_x = -100
        canada_target_y = 60
    else:
        c_bounds = canada_squeezed.total_bounds
        canada_target_x = c_bounds[2]
        canada_target_y = (c_bounds[1] + c_bounds[3]) / 2
        
    gl_bounds = greenland_scaled.total_bounds
    gl_curr_x = gl_bounds[0]
    gl_curr_y = (gl_bounds[1] + gl_bounds[3]) / 2
    
    dx_gl = (canada_target_x - gl_curr_x) + 2 - 10
    dy_gl = (canada_target_y - gl_curr_y) + 10
    
    greenland_final, gl_grid_final = transform_geom_and_grid(
        greenland_scaled, gl_grid,
        affinity.translate, xoff=dx_gl, yoff=dy_gl
    )
    blocks.append({'geom': greenland_final, 'type': 'translate_scale_xy', 'params': {'dx': dx_gl, 'dy': dy_gl, 'xfact': 0.5, 'yfact': 0.5, 'origin': (gl_centroid.x, gl_centroid.y)}})
    
    # D. Move Eurasia Left (and Africa)
    print("Moving Eurasia and Africa...")
    africa = rest[rest['CONTINENT'] == 'Africa']
    other_rest = rest[rest['CONTINENT'] != 'Africa']
    
    png = other_rest[other_rest['ADMIN'] == 'Papua New Guinea']
    other_rest = other_rest[other_rest['ADMIN'] != 'Papua New Guinea']
    
    if not png.empty:
        png_geom, png_grid = transform_geom_and_grid(png, global_grid, lambda x: x)
        eurasia_squeezed = pd.concat([eurasia_squeezed, png_geom])
        eurasia_grid_combined = pd.concat([eurasia_grid_combined, png_grid])

    cv = other_rest[(other_rest['ADMIN'] == 'Cape Verde') | (other_rest['ADMIN'] == 'Cabo Verde')]
    other_rest = other_rest[~other_rest['ADMIN'].isin(['Cape Verde', 'Cabo Verde'])]
    
    if not cv.empty:
        cv_geom, cv_grid = transform_geom_and_grid(cv, global_grid, lambda x: x)
        eurasia_squeezed = pd.concat([eurasia_squeezed, cv_geom])
        eurasia_grid_combined = pd.concat([eurasia_grid_combined, cv_grid])

    afro_eurasia = pd.concat([eurasia_squeezed, africa])
    
    afro_eurasia_exploded = afro_eurasia.explode(index_parts=False)
    main_body = afro_eurasia_exploded[afro_eurasia_exploded.geometry.centroid.x > -50]
    
    if not main_body.empty:
        ea_min_x = main_body.total_bounds[0]
    else:
        ea_min_x = afro_eurasia.total_bounds[0]
    
    am_main = americas_union.intersection(box(-180, -90, 20, 90))
    if am_main.is_empty:
        am_main = americas_union

    am_bounds = am_main.bounds
    am_max_x = am_bounds[2]
    
    gap = -25.0
    dx_ea = (am_max_x - ea_min_x) + gap
    dx_ea = dx_ea - 15
    print(f"Final shift: {dx_ea}")
    
    eurasia_final, eurasia_grid_final = transform_geom_and_grid(
        eurasia_squeezed, eurasia_grid_combined,
        affinity.translate, xoff=dx_ea, yoff=0
    )
    
    # Record blocks
    if not europe_geom.empty:
        europe_final_geom = europe_geom.copy()
        europe_final_geom.geometry = europe_geom.geometry.translate(xoff=dx_ea, yoff=0)
        blocks.append({'geom': europe_final_geom, 'type': 'translate', 'params': {'dx': dx_ea, 'dy': 0}})

    if not asia_rest_geom.empty:
        asia_final_geom = asia_rest_geom.copy()
        asia_final_geom.geometry = asia_rest_geom.geometry.translate(xoff=dx_ea, yoff=0)
        blocks.append({'geom': asia_final_geom, 'type': 'translate', 'params': {'dx': dx_ea, 'dy': 0}})
        
    if not r_west_geom.empty:
        r_west_final_geom = r_west_geom.copy()
        r_west_final_geom.geometry = r_west_geom.geometry.translate(xoff=dx_ea, yoff=0)
        blocks.append({'geom': r_west_final_geom, 'type': 'translate', 'params': {'dx': dx_ea, 'dy': 0}})
        
    if not r_east_squeezed.empty:
        r_east_final_geom = r_east_squeezed.copy()
        r_east_final_geom.geometry = r_east_squeezed.geometry.translate(xoff=dx_ea, yoff=0)
        blocks.append({'geom': r_east_final_geom, 'type': 'translate_scale_x', 'params': {'dx': dx_ea, 'dy': 0, 'xfact': 0.5, 'origin': (140, re_cent_y)}})
    
    if not png.empty:
        png_final_geom = png_geom.copy()
        png_final_geom.geometry = png_geom.geometry.translate(xoff=dx_ea, yoff=0)
        blocks.append({'geom': png_final_geom, 'type': 'translate', 'params': {'dx': dx_ea, 'dy': 0}})
        
    if not cv.empty:
        cv_final_geom = cv_geom.copy()
        cv_final_geom.geometry = cv_geom.geometry.translate(xoff=dx_ea, yoff=0)
        blocks.append({'geom': cv_final_geom, 'type': 'translate', 'params': {'dx': dx_ea, 'dy': 0}})

    africa_final, africa_grid_final = transform_geom_and_grid(
        africa, global_grid,
        affinity.translate, xoff=dx_ea, yoff=0
    )
    blocks.append({'geom': africa_final, 'type': 'translate', 'params': {'dx': dx_ea, 'dy': 0}})
    
    print("Processing Iceland...")
    iceland_final, iceland_grid_final = transform_geom_and_grid(
        iceland, global_grid,
        affinity.translate, xoff=dx_ea, yoff=-5
    )
    blocks.append({'geom': iceland_final, 'type': 'translate', 'params': {'dx': dx_ea, 'dy': -5}})
    
    print("Processing Maritime Lines...")
    if not maritime.empty:
        maritime_final = maritime.copy()
        maritime_final.geometry = maritime.geometry.translate(xoff=dx_ea, yoff=0)
        # Note: Maritime lines are not used in grid generation, so no block needed unless we want to rasterize them
        # But we do need to save them.
    else:
        maritime_final = maritime
    
    print("Processing Australia...")
    india_moved = eurasia_final[eurasia_final['ADMIN'] == 'India']
    if india_moved.empty:
        india_target_x = 78 + dx_ea
        india_target_y = 8
    else:
        i_bounds = india_moved.total_bounds
        india_target_x = (i_bounds[0] + i_bounds[2]) / 2
        india_target_y = i_bounds[1]
        
    aus_bounds = australia.total_bounds
    aus_curr_x = (aus_bounds[0] + aus_bounds[2]) / 2
    aus_curr_y = aus_bounds[3]
    
    dx_aus = india_target_x - aus_curr_x
    dy_aus = (india_target_y - aus_curr_y) - 7
    
    australia_final, aus_grid_final = transform_geom_and_grid(
        australia, global_grid,
        affinity.translate, xoff=dx_aus, yoff=dy_aus
    )
    blocks.append({'geom': australia_final, 'type': 'translate', 'params': {'dx': dx_aus, 'dy': dy_aus}})
    
    print("Processing New Zealand...")
    aus_final_bounds = australia_final.total_bounds
    aus_max_x = aus_final_bounds[2]
    
    nz_exploded = nz.explode(index_parts=False)
    nz_east = nz_exploded[nz_exploded.geometry.centroid.x >= 0]
    nz_west = nz_exploded[nz_exploded.geometry.centroid.x < 0]
    
    if not nz_east.empty:
        nz_min_x = nz_east.total_bounds[0]
    else:
        nz_min_x = 166
    
    dx_nz = (aus_max_x - nz_min_x) + 2
    dy_nz = dy_aus
    
    nz_east_final, nz_east_grid = transform_geom_and_grid(
        nz_east, global_grid,
        affinity.translate, xoff=dx_nz, yoff=dy_nz
    )
    blocks.append({'geom': nz_east_final, 'type': 'translate', 'params': {'dx': dx_nz, 'dy': dy_nz}})
    
    if not nz_west.empty:
        nz_west_final, nz_west_grid = transform_geom_and_grid(
            nz_west, global_grid,
            affinity.translate, xoff=dx_nz + 360, yoff=dy_nz
        )
        blocks.append({'geom': nz_west_final, 'type': 'translate', 'params': {'dx': dx_nz + 360, 'dy': dy_nz}})
        nz_final = pd.concat([nz_east_final, nz_west_final], ignore_index=True)
        nz_grid_final = pd.concat([nz_east_grid, nz_west_grid], ignore_index=True)
    else:
        nz_final = nz_east_final
        nz_grid_final = nz_east_grid
    
    print("Processing Antarctica...")
    antarctica = other_rest[other_rest['ADMIN'] == 'Antarctica']
    other_rest = other_rest[other_rest['ADMIN'] != 'Antarctica']
    
    if not antarctica.empty:
        ant_centroid = unary_union(antarctica.geometry).centroid
        ant_scaled, ant_grid = transform_geom_and_grid(
            antarctica, global_grid,
            affinity.scale, xfact=0.5, yfact=0.5, origin=ant_centroid
        )
        
        if not africa_final.empty:
            af_bounds = africa_final.total_bounds
        else:
            af_bounds = [0, 0, 0, 0]

        if not australia_final.empty:
            aus_bounds = australia_final.total_bounds
        else:
            aus_bounds = af_bounds
            
        min_y = min(af_bounds[1], aus_bounds[1])
        target_y = min_y - 5 + 10 + 5
        
        min_x = min(af_bounds[0], aus_bounds[0])
        max_x = max(af_bounds[2], aus_bounds[2])
        target_x = (min_x + max_x) / 2 + 25 + 2
        
        ant_bounds = ant_scaled.total_bounds
        curr_x = (ant_bounds[0] + ant_bounds[2]) / 2
        curr_y = ant_bounds[3]
        
        dx_ant = target_x - curr_x
        dy_ant = target_y - curr_y
        
        ant_final, ant_grid_final = transform_geom_and_grid(
            ant_scaled, ant_grid,
            affinity.translate, xoff=dx_ant, yoff=dy_ant
        )
        blocks.append({'geom': ant_final, 'type': 'translate_scale_xy', 'params': {'dx': dx_ant, 'dy': dy_ant, 'xfact': 0.5, 'yfact': 0.5, 'origin': (ant_centroid.x, ant_centroid.y)}})
    else:
        ant_final = gpd.GeoDataFrame(columns=other_rest.columns, crs=other_rest.crs)
        ant_grid_final = gpd.GeoDataFrame(columns=global_grid.columns, crs=global_grid.crs)

    # Combine everything
    final_gdf = pd.concat([
        americas_squeezed, eurasia_final, africa_final, 
        greenland_final, australia_final, nz_final, iceland_final, ant_final
    ], ignore_index=True)
    
    final_grid_gdf = pd.concat([
        americas_grid, eurasia_grid_final, africa_grid_final,
        gl_grid_final, aus_grid_final, nz_grid_final, iceland_grid_final, ant_grid_final
    ], ignore_index=True)
    
    if not maritime_final.empty:
        # Add maritime to final gdf but it's line strings
        final_gdf = pd.concat([final_gdf, maritime_final], ignore_index=True)
    
    print(f"Saving to {OUTPUT_GEOJSON}...")
    final_gdf.to_file(OUTPUT_GEOJSON, driver='GeoJSON')
    
    print(f"Saving preview image to {OUTPUT_IMG}...")
    fig, ax = plt.subplots(figsize=(20, 10))
    
    polygons = final_gdf[final_gdf.geometry.type.isin(['Polygon', 'MultiPolygon'])]
    lines = final_gdf[final_gdf.geometry.type.isin(['LineString', 'MultiLineString'])]
    
    if not polygons.empty:
        polygons.plot(ax=ax, color='lightgray', edgecolor='black', linewidth=0.5)
    
    if not lines.empty:
        # Check if they are grid or maritime
        # Maritime usually don't have 'geometry' as only column?
        # Actually in final_gdf they are mixed.
        # We can distinguish by source or just plot all lines blue
        lines.plot(ax=ax, color='blue', linestyle='--', linewidth=0.5)
        
    final_grid_gdf.plot(ax=ax, color='gray', alpha=0.3, linewidth=0.3)
    
    plt.title("Fangdou Global Land Projection")
    plt.axis('off')
    plt.savefig(OUTPUT_IMG, dpi=150)
    plt.close()
    
    # Generate NetCDF Grid
    generate_nc_grid(blocks, OUTPUT_NC)
    
    print("Done.")

if __name__ == "__main__":
    main()
