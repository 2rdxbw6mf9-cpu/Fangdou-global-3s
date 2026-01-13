import xarray as xr
import numpy as np
import matplotlib.pyplot as plt
import geopandas as gpd
import os
import matplotlib.colors as mcolors

# Configuration
DATA_DIR = "./data"
OUTPUT_DIR = "./output"

INPUT_NC = os.path.join(DATA_DIR, "sample_weather.nc")
GRID_NC = os.path.join(OUTPUT_DIR, "fangdou_grid.nc")
SQUEEZED_GEOJSON = os.path.join(OUTPUT_DIR, "fangdou_world.geojson")
OUTPUT_IMG = os.path.join(OUTPUT_DIR, "fangdou_weather_demo.png")

# Set font
plt.rcParams['font.sans-serif'] = ['Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False

def reproject_to_grid(temp_data, grid_nc_path):
    print("Loading target grid...")
    grid_ds = xr.open_dataset(grid_nc_path)
    lon_orig = grid_ds['lon_orig']
    lat_orig = grid_ds['lat_orig']
    
    print("Interpolating to squeezed grid...")
    # temp_data is a DataArray (lat, lon)
    # Adjust Longitude to -180 to 180 if needed
    if temp_data.longitude.max() > 180:
        temp_data.coords['longitude'] = (temp_data.coords['longitude'] + 180) % 360 - 180
        temp_data = temp_data.sortby(temp_data.longitude)
        
    reprojected = temp_data.interp(
        latitude=lat_orig, 
        longitude=lon_orig, 
        method='linear'
    )
    
    reprojected = reprojected.drop_vars(['latitude', 'longitude']) 
    reprojected.coords['lat'] = grid_ds['lat']
    reprojected.coords['lon'] = grid_ds['lon']
    
    return reprojected

def plot_squeezed_temp(temp_da, output_path):
    print("Plotting...")
    
    fig, ax = plt.subplots(figsize=(15, 8))
    
    lons = temp_da.lon.values
    lats = temp_da.lat.values
    
    # Convert to Celsius if Kelvin
    vals = temp_da.values
    if np.nanmean(vals) > 200:
        vals = vals - 273.15
        label = 'Temperature [°C]'
    else:
        label = 'Temperature [°C]' # Assume already C if low
        
    cmap = plt.get_cmap('RdYlBu_r')
    vmin = -40
    vmax = 40
    
    mesh = ax.pcolormesh(lons, lats, vals, cmap=cmap, vmin=vmin, vmax=vmax, shading='auto')
    
    cax = ax.inset_axes([0.02, 0.05, 0.015, 0.35])
    cbar = plt.colorbar(mesh, cax=cax, orientation='vertical')
    cbar.set_label(label, fontsize=10)
    cbar.ax.tick_params(labelsize=8)
    
    # Plot Boundaries
    if os.path.exists(SQUEEZED_GEOJSON):
        print("Loading boundary overlay...")
        world = gpd.read_file(SQUEEZED_GEOJSON)
        
        polygons = world[world.geometry.type.isin(['Polygon', 'MultiPolygon'])]
        lines = world[world.geometry.type.isin(['LineString', 'MultiLineString'])]
        
        # Plot Polygons (Land boundaries)
        # if not polygons.empty:
        #     polygons.plot(ax=ax, facecolor='none', edgecolor='black', linewidth=0.3, alpha=0.8)
            
        # Plot Lines (Maritime + Grid lines if any)
        if not lines.empty:
            lines.plot(ax=ax, color='lightblue', linestyle='--', linewidth=0.5, alpha=0.7)
            
    else:
        print("Warning: Squeezed world GeoJSON not found.")
        
    ax.set_xlim(-155, 130)
    ax.set_ylim(-58, 85)
        
    plt.title("Global Land Temperature Distribution (Fangdou Projection)", fontsize=16)
    plt.axis('off')
    
    plt.savefig(output_path, dpi=300, bbox_inches='tight')
    plt.close()
    print(f"Saved to {output_path}")

def main():
    if not os.path.exists(INPUT_NC):
        print(f"Error: {INPUT_NC} not found.")
        return
        
    if not os.path.exists(GRID_NC):
        print(f"Error: {GRID_NC} not found. Please run fangdou_global_vec_trans.py first.")
        return

    print(f"Loading data from {INPUT_NC}...")
    ds = xr.open_dataset(INPUT_NC)
    
    # Identify var
    t_var = 't2m' if 't2m' in ds else '2t'
    if t_var not in ds:
        # Fallback to first var
        t_var = list(ds.data_vars)[0]
        
    temp_da = ds[t_var]
    
    # Reproject
    temp_squeezed = reproject_to_grid(temp_da, GRID_NC)
    
    # Plot
    plot_squeezed_temp(temp_squeezed, OUTPUT_IMG)
    print("Done.")

if __name__ == "__main__":
    main()
