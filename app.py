# ------------------------------
# Solar Energy Potential – Ernakulam Demo (No OSMnx Version)
# ------------------------------
# Install requirements:
# pip install pandas geopandas shapely requests streamlit folium streamlit-folium matplotlib
# ------------------------------

import geopandas as gpd
import requests
import streamlit as st
import folium
from streamlit_folium import st_folium
import matplotlib.pyplot as plt
import pandas as pd
from shapely.geometry import Polygon, MultiPolygon, shape
import json
import warnings
warnings.filterwarnings('ignore')

# Streamlit config
st.set_page_config(page_title="Solar Energy Potential – Ernakulam", layout="wide")

# ------------------------------
# 1. Get rooftops using Overpass API directly
# ------------------------------
@st.cache_data
def get_rooftops_overpass():
    """
    Fetch building footprints using OpenStreetMap Overpass API directly.
    This avoids OSMnx dependency issues.
    """
    # Bounding box for Ernakulam area
    north, south, east, west = 9.991, 9.970, 76.305, 76.285
    
    # Overpass API query
    overpass_query = f"""
    [out:json][timeout:25];
    (
      way["building"]({south},{west},{north},{east});
      relation["building"]({south},{west},{north},{east});
    );
    out geom;
    """
    
    try:
        st.info("Fetching building data from OpenStreetMap Overpass API...")
        
        # Query Overpass API
        overpass_url = "http://overpass-api.de/api/interpreter"
        response = requests.post(overpass_url, data=overpass_query, timeout=30)
        response.raise_for_status()
        
        data = response.json()
        
        if not data.get('elements'):
            st.warning("No building data found in this area.")
            return gpd.GeoDataFrame()
        
        # Parse the response into geometries
        geometries = []
        for element in data['elements']:
            try:
                if element['type'] == 'way' and 'geometry' in element:
                    # Create polygon from way coordinates
                    coords = [(node['lon'], node['lat']) for node in element['geometry']]
                    if len(coords) >= 3:
                        # Close the polygon if it's not already closed
                        if coords[0] != coords[-1]:
                            coords.append(coords[0])
                        geom = Polygon(coords)
                        if geom.is_valid and geom.area > 0:
                            geometries.append(geom)
                            
            except Exception as e:
                continue  # Skip invalid geometries
        
        if not geometries:
            st.warning("No valid building geometries found.")
            return gpd.GeoDataFrame()
        
        # Create GeoDataFrame
        gdf = gpd.GeoDataFrame(geometry=geometries, crs='EPSG:4326')
        
        st.success(f"✅ Successfully fetched {len(gdf)} buildings from Overpass API")
        
        # Store original coordinates for map display
        gdf_original = gdf.copy()
        
        # Convert to metric CRS for area calculation
        gdf = gdf.to_crs(epsg=32643)  # UTM zone 43N (Kerala)
        gdf["area_m2"] = gdf.geometry.area
        
        # Add back original geometry for mapping
        gdf["geometry_original"] = gdf_original.geometry
        
        # Filter reasonable building sizes
        initial_count = len(gdf)
        gdf = gdf[gdf["area_m2"] > 20]  # remove very small structures
        gdf = gdf[gdf["area_m2"] < 10000]  # remove unreasonably large areas
        final_count = len(gdf)
        
        st.info(f"After filtering: {final_count} buildings (removed {initial_count - final_count} outliers)")
        
        # Keep only necessary columns
        gdf = gdf[["geometry", "geometry_original", "area_m2"]].reset_index(drop=True)
        
        return gdf
        
    except requests.exceptions.RequestException as e:
        st.error(f"Network error fetching buildings: {e}")
        return gpd.GeoDataFrame()
    except Exception as e:
        st.error(f"Error processing building data: {e}")
        return gpd.GeoDataFrame()

# ------------------------------
# 2. Sample data fallback
# ------------------------------
@st.cache_data
def create_sample_buildings():
    """
    Create sample building data if OSM fetch fails.
    This ensures the demo can still run.
    """
    st.warning("Using sample building data for demonstration.")
    
    # Create sample buildings in Ernakulam area
    buildings_data = [
        {"lat": 9.9845, "lon": 76.2932, "area": 150},
        {"lat": 9.9820, "lon": 76.2945, "area": 200},
        {"lat": 9.9835, "lon": 76.2920, "area": 120},
        {"lat": 9.9860, "lon": 76.2940, "area": 180},
        {"lat": 9.9840, "lon": 76.2960, "area": 250},
        {"lat": 9.9825, "lon": 76.2935, "area": 300},
        {"lat": 9.9850, "lon": 76.2925, "area": 160},
        {"lat": 9.9830, "lon": 76.2950, "area": 220},
        {"lat": 9.9855, "lon": 76.2915, "area": 190},
        {"lat": 9.9815, "lon": 76.2955, "area": 140},
    ]
    
    # Create simple square geometries
    geometries = []
    areas = []
    
    for building in buildings_data:
        # Create a small square around each point (approximately building-sized)
        size = 0.0001  # degrees (roughly 10-15 meters)
        lat, lon = building["lat"], building["lon"]
        
        square = Polygon([
            (lon - size, lat - size),
            (lon + size, lat - size),
            (lon + size, lat + size),
            (lon - size, lat + size),
            (lon - size, lat - size)
        ])
        
        geometries.append(square)
        areas.append(building["area"])
    
    gdf = gpd.GeoDataFrame(geometry=geometries, crs='EPSG:4326')
    gdf["area_m2"] = areas
    gdf["geometry_original"] = gdf.geometry.copy()
    
    return gdf

# ------------------------------
# 3. Get solar irradiance (with fallback)
# ------------------------------
@st.cache_data
def get_irradiance(lat, lon):
    """
    Fetch average daily solar irradiance from NASA POWER API.
    If API fails, return default ~5.0 kWh/m²/day for Kerala.
    """
    # Validate coordinates
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        st.warning(f"Invalid coordinates: lat={lat}, lon={lon}. Using default irradiance.")
        return 5.0
    
    url = f"https://power.larc.nasa.gov/api/temporal/climatology/point"
    params = {
        'parameters': 'ALLSKY_SFC_SW_DWN',
        'community': 'RE',
        'longitude': lon,
        'latitude': lat,
        'format': 'JSON'
    }
    
    try:
        r = requests.get(url, params=params, timeout=15)
        r.raise_for_status()
        data = r.json()
        
        if "properties" in data and "parameter" in data["properties"]:
            # Get annual average (convert from MJ/m²/day to kWh/m²/day)
            irradiance_mj = data['properties']['parameter']['ALLSKY_SFC_SW_DWN']['ANN']
            irradiance_kwh = irradiance_mj * 0.2778  # Convert MJ to kWh
            return irradiance_kwh
        else:
            st.warning("NASA API returned no data. Using default value (5.2 kWh/m²/day for Kerala).")
            return 5.2
            
    except requests.exceptions.RequestException as e:
        st.warning(f"Error fetching irradiance (network): Using default value (5.2 kWh/m²/day).")
        return 5.2
    except Exception as e:
        st.warning(f"Error processing irradiance data: Using default value (5.2 kWh/m²/day).")
        return 5.2

# ------------------------------
# 4. Main Application
# ------------------------------
def main():
    st.title("☀️ Solar Energy Potential – Ernakulam Demo")
    
    # Try to get real building data, fallback to sample data
    with st.spinner("Loading building data..."):
        gdf = get_rooftops_overpass()
        
        if gdf.empty:
            st.warning("Could not fetch real building data. Using sample data for demonstration.")
            gdf = create_sample_buildings()
    
    if gdf.empty:
        st.error("No building data available. Please check your internet connection.")
        st.stop()
    
    # Calculate center using original coordinates
    if "geometry_original" in gdf.columns:
        center_geom = gdf["geometry_original"].unary_union.centroid
    else:
        center_geom = gdf.geometry.unary_union.centroid
    lat, lon = center_geom.y, center_geom.x
    
    st.info(f"Analyzing {len(gdf)} buildings. Center coordinates: {lat:.4f}, {lon:.4f}")
    
    with st.spinner("Fetching solar irradiance data..."):
        irradiance = get_irradiance(lat, lon)
    
    st.success(f"Solar irradiance: {irradiance:.2f} kWh/m²/day")
    
    # Energy calculations
    panel_eff = 0.18      # 18% solar panel efficiency
    system_derate = 0.75  # System losses (inverter, wiring, shading, etc.)
    usable_roof_ratio = 0.6  # Only 60% of roof area typically usable for panels
    
    annual_irr_kwh_m2 = irradiance * 365
    gdf["usable_area_m2"] = gdf["area_m2"] * usable_roof_ratio
    gdf["annual_kwh"] = gdf["usable_area_m2"] * annual_irr_kwh_m2 * panel_eff * system_derate
    gdf["annual_savings_inr"] = gdf["annual_kwh"] * 7  # ₹7/kWh electricity tariff
    gdf["co2_savings_kg"] = gdf["annual_kwh"] * 0.7  # ~0.7 kg CO2 per kWh in India
    
    # ------------------------------
    # 5. Interactive Map
    # ------------------------------
    st.subheader("🗺️ Interactive Rooftop Solar Potential Map")
    
    # Create color scale based on energy potential
    max_kwh = gdf["annual_kwh"].max()
    min_kwh = gdf["annual_kwh"].min()
    
    def get_color(kwh):
        """Get color based on energy potential"""
        if max_kwh == min_kwh:
            return 'green'
        ratio = (kwh - min_kwh) / (max_kwh - min_kwh)
        if ratio < 0.33:
            return 'red'
        elif ratio < 0.66:
            return 'orange'
        else:
            return 'green'
    
    m = folium.Map(location=[lat, lon], zoom_start=16)
    
    # Use appropriate geometry column
    geom_col = "geometry_original" if "geometry_original" in gdf.columns else "geometry"
    
    for _, row in gdf.iterrows():
        color = get_color(row["annual_kwh"])
        folium.GeoJson(
            row[geom_col],
            style_function=lambda x, color=color: {
                'fillColor': color,
                'color': 'black',
                'weight': 1,
                'fillOpacity': 0.7
            },
            tooltip=folium.Tooltip(
                f"""
                <b>Building Solar Potential</b><br>
                Total Area: {row['area_m2']:.1f} m²<br>
                Usable Area: {row['usable_area_m2']:.1f} m²<br>
                Annual Energy: {row['annual_kwh']:.0f} kWh<br>
                Annual Savings: ₹{row['annual_savings_inr']:,.0f}<br>
                CO₂ Savings: {row['co2_savings_kg']:.0f} kg/year
                """,
                permanent=False
            )
        ).add_to(m)
    
    # Add legend
    legend_html = f'''
    <div style="position: fixed; 
                bottom: 50px; left: 50px; width: 220px; height: 100px; 
                background-color: white; border:2px solid grey; z-index:9999; 
                font-size:14px; padding: 10px; border-radius: 5px;">
    <b>Solar Potential</b><br>
    <span style="color:red">🟥</span> Low ({min_kwh:.0f}-{min_kwh + (max_kwh-min_kwh)/3:.0f} kWh)<br>
    <span style="color:orange">🟧</span> Medium ({min_kwh + (max_kwh-min_kwh)/3:.0f}-{min_kwh + 2*(max_kwh-min_kwh)/3:.0f} kWh)<br>
    <span style="color:green">🟩</span> High ({min_kwh + 2*(max_kwh-min_kwh)/3:.0f}-{max_kwh:.0f} kWh)
    </div>
    '''
    m.get_root().html.add_child(folium.Element(legend_html))
    
    st_folium(m, width=800, height=600)
    
    # ------------------------------
    # 6. Summary Statistics
    # ------------------------------
    st.subheader("📊 Summary Statistics")
    
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric("Total Buildings", len(gdf))
        st.metric("Total Roof Area", f"{gdf['area_m2'].sum():,.0f} m²")
    
    with col2:
        st.metric("Total Annual Energy", f"{gdf['annual_kwh'].sum():,.0f} kWh")
        st.metric("Average per Building", f"{gdf['annual_kwh'].mean():,.0f} kWh")
    
    with col3:
        st.metric("Total Annual Savings", f"₹{gdf['annual_savings_inr'].sum():,.0f}")
        st.metric("Average per Building", f"₹{gdf['annual_savings_inr'].mean():,.0f}")
    
    with col4:
        st.metric("Total CO₂ Savings", f"{gdf['co2_savings_kg'].sum():,.0f} kg/year")
        st.metric("Equivalent Trees", f"{int(gdf['co2_savings_kg'].sum() / 22):,}")  # ~22kg CO2/tree/year
    
    # ------------------------------
    # 7. Charts
    # ------------------------------
    st.subheader("📈 Analysis Charts")
    
    col1, col2 = st.columns(2)
    
    with col1:
        # Chart 1 – Area vs Energy
        fig1, ax1 = plt.subplots(figsize=(8, 6))
        ax1.scatter(gdf["area_m2"], gdf["annual_kwh"], alpha=0.6, s=30, color='blue')
        ax1.set_xlabel("Rooftop Area (m²)")
        ax1.set_ylabel("Annual Energy Potential (kWh)")
        ax1.set_title("Rooftop Area vs Annual Energy Potential")
        ax1.grid(True, alpha=0.3)
        st.pyplot(fig1)
    
    with col2:
        # Chart 2 – Energy Distribution
        fig2, ax2 = plt.subplots(figsize=(8, 6))
        gdf["annual_kwh"].hist(ax=ax2, bins=15, alpha=0.7, color='green', edgecolor='black')
        ax2.set_xlabel("Annual Energy Potential (kWh)")
        ax2.set_ylabel("Number of Buildings")
        ax2.set_title("Distribution of Solar Energy Potential")
        ax2.grid(True, alpha=0.3)
        st.pyplot(fig2)
    
    # Chart 3 – Savings vs CO2
    fig3, ax3 = plt.subplots(figsize=(10, 6))
    ax3.scatter(gdf["annual_savings_inr"], gdf["co2_savings_kg"], alpha=0.6, s=40, color='orange')
    ax3.set_xlabel("Annual Savings (₹)")
    ax3.set_ylabel("CO₂ Savings (kg/year)")
    ax3.set_title("Financial Savings vs Environmental Impact")
    ax3.grid(True, alpha=0.3)
    st.pyplot(fig3)
    
    # ------------------------------
    # 8. Top Performers
    # ------------------------------
    if len(gdf) >= 5:
        st.subheader("🏆 Top Buildings by Solar Potential")
        top_buildings = gdf.nlargest(min(10, len(gdf)), 'annual_kwh')[['area_m2', 'annual_kwh', 'annual_savings_inr', 'co2_savings_kg']]
        top_buildings.index = range(1, len(top_buildings) + 1)
        top_buildings.columns = ['Area (m²)', 'Annual Energy (kWh)', 'Annual Savings (₹)', 'CO₂ Savings (kg)']
        
        # Format the dataframe for better display
        formatted_df = top_buildings.copy()
        for col in formatted_df.columns:
            formatted_df[col] = formatted_df[col].round(0).astype(int)
        
        st.dataframe(formatted_df, use_container_width=True)
    
    # ------------------------------
    # 9. Export Options
    # ------------------------------
    st.subheader("💾 Export Data")
    
    col1, col2 = st.columns(2)
    
    with col1:
        # Prepare export data
        export_df = gdf[['area_m2', 'usable_area_m2', 'annual_kwh', 'annual_savings_inr', 'co2_savings_kg']].copy()
        export_df.columns = ['Total_Area_m2', 'Usable_Area_m2', 'Annual_Energy_kWh', 'Annual_Savings_INR', 'CO2_Savings_kg']
        
        csv_data = export_df.to_csv(index=False)
        st.download_button(
            label="📄 Download CSV Report",
            data=csv_data,
            file_name=f"ernakulam_solar_analysis_{pd.Timestamp.now().strftime('%Y%m%d')}.csv",
            mime="text/csv"
        )
    
    with col2:
        # Summary report
        summary_report = f"""
Solar Energy Analysis Summary - Ernakulam
Generated on: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')}

Area Analyzed: Ernakulam District Sample
Buildings Analyzed: {len(gdf)}
Solar Irradiance: {irradiance:.2f} kWh/m²/day

TOTALS:
- Total Roof Area: {gdf['area_m2'].sum():,.0f} m²
- Usable Roof Area: {gdf['usable_area_m2'].sum():,.0f} m²
- Annual Energy Potential: {gdf['annual_kwh'].sum():,.0f} kWh
- Annual Cost Savings: ₹{gdf['annual_savings_inr'].sum():,.0f}
- Annual CO₂ Reduction: {gdf['co2_savings_kg'].sum():,.0f} kg

AVERAGES PER BUILDING:
- Average Roof Area: {gdf['area_m2'].mean():.0f} m²
- Average Energy Potential: {gdf['annual_kwh'].mean():,.0f} kWh/year
- Average Annual Savings: ₹{gdf['annual_savings_inr'].mean():,.0f}

Parameters Used:
- Panel Efficiency: {panel_eff*100}%
- System Efficiency: {system_derate*100}%
- Usable Roof Ratio: {usable_roof_ratio*100}%
- Electricity Tariff: ₹7/kWh
"""
        
        st.download_button(
            label="📋 Download Summary Report",
            data=summary_report,
            file_name=f"ernakulam_solar_summary_{pd.Timestamp.now().strftime('%Y%m%d')}.txt",
            mime="text/plain"
        )
    
    # Success message
    st.success("✅ Analysis completed successfully!")
    
    # Additional info
    with st.expander("ℹ️ About This Analysis"):
        st.markdown("""
        **Data Sources:**
        - Building footprints: OpenStreetMap via Overpass API
        - Solar irradiance: NASA POWER API (with Kerala default fallback)
        
        **Assumptions:**
        - Solar panel efficiency: 18%
        - System losses: 25% (inverters, wiring, shading)
        - Usable roof area: 60% of total roof area
        - Electricity tariff: ₹7/kWh
        - CO₂ emission factor: 0.7 kg/kWh
        
        **Installation Requirements:**
        ```
        pip install pandas geopandas shapely requests streamlit folium streamlit-folium matplotlib
        ```
        
        **Note:** This analysis uses a sample area in Ernakulam. 
        Results are estimates and actual performance may vary based on 
        roof orientation, shading, local regulations, and other factors.
        """)

if __name__ == "__main__":
    main()