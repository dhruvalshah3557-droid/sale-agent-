"""Discover independent jewellery businesses from OpenStreetMap.

Free, no API key. Queries Overpass for shops tagged jewelry/watch in the
target cities, keeps only those with real contact details (website, phone or
email), drops the big chains and any company already in the prospect CSV, and
writes a deduped CSV matching the Colour Diam sheet columns.

    .venv/bin/python scripts/discover_osm.py
    .venv/bin/python scripts/discover_osm.py --city "London" --limit 40
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "prospects_sheet.csv"
PROGRESS_PATH = PROJECT_ROOT / "data" / "discover_progress.txt"
HEADER = ["sr no", "person name", "company name", "country", "city",
          "address", "email address", "contact number", "instagram", "website"]
COL_COMPANY = HEADER.index("company name")
COL_EMAIL = HEADER.index("email address")
COL_PHONE = HEADER.index("contact number")

# City -> (country, south, west, north, east). Boxes around the trade
# districts so we get shops, not the whole metro. Grouped by country.
CITIES: dict[str, tuple[str, float, float, float, float]] = {
    # United States
    "New York": ("United States", 40.70, -74.05, 40.82, -73.93),
    "Los Angeles": ("United States", 33.95, -118.45, 34.15, -118.15),
    "Beverly Hills": ("United States", 34.06, -118.42, 34.09, -118.38),
    "Santa Monica": ("United States", 34.00, -118.51, 34.03, -118.47),
    "Pasadena": ("United States", 34.13, -118.17, 34.16, -118.13),
    "Newport Beach": ("United States", 33.59, -117.90, 33.63, -117.86),
    "Long Beach": ("United States", 33.74, -118.19, 33.81, -118.09),
    "Glendale": ("United States", 34.12, -118.28, 34.17, -118.22),
    "Burbank": ("United States", 34.16, -118.34, 34.20, -118.28),
    "Torrance": ("United States", 33.80, -118.38, 33.85, -118.30),
    "Downtown Los Angeles": ("United States", 33.97, -118.28, 34.06, -118.22),
    "West Hollywood": ("United States", 34.08, -118.39, 34.10, -118.35),
    "Culver City": ("United States", 33.99, -118.42, 34.03, -118.38),
    "Sherman Oaks": ("United States", 34.14, -118.46, 34.17, -118.42),
    "Woodland Hills": ("United States", 34.16, -118.62, 34.19, -118.58),
    "Irvine": ("United States", 33.64, -117.84, 33.72, -117.76),
    "Anaheim": ("United States", 33.81, -117.94, 33.87, -117.86),
    "Huntington Beach": ("United States", 33.64, -118.03, 33.70, -117.97),
    "Miami": ("United States", 25.70, -80.30, 25.90, -80.10),
    "Boca Raton": ("United States", 26.33, -80.13, 26.37, -80.09),
    "Fort Lauderdale": ("United States", 26.10, -80.17, 26.15, -80.12),
    "Naples": ("United States", 26.12, -81.82, 26.17, -81.78),
    "Sarasota": ("United States", 27.31, -82.56, 27.36, -82.52),
    "Chicago": ("United States", 41.82, -87.72, 41.95, -87.58),
    "Dallas": ("United States", 32.70, -96.90, 32.85, -96.72),
    "Fort Worth": ("United States", 32.70, -97.38, 32.80, -97.28),
    "Plano": ("United States", 32.99, -96.76, 33.05, -96.68),
    "Houston": ("United States", 29.68, -95.45, 29.83, -95.28),
    "San Antonio": ("United States", 29.40, -98.55, 29.50, -98.42),
    "Austin": ("United States", 30.20, -97.82, 30.32, -97.68),
    "Atlanta": ("United States", 33.68, -84.48, 33.82, -84.32),
    "Savannah": ("United States", 32.05, -81.12, 32.10, -81.06),
    "Charleston": ("United States", 32.76, -79.96, 32.81, -79.91),
    "Charlotte": ("United States", 35.16, -80.92, 35.28, -80.78),
    "Raleigh": ("United States", 35.75, -78.70, 35.82, -78.60),
    "Richmond": ("United States", 37.50, -77.50, 37.57, -77.43),
    "San Francisco": ("United States", 37.72, -122.48, 37.82, -122.36),
    "San Diego": ("United States", 32.65, -117.22, 32.78, -117.10),
    "La Jolla": ("United States", 32.83, -117.29, 32.86, -117.25),
    "Philadelphia": ("United States", 39.88, -75.24, 39.99, -75.10),
    "Pittsburgh": ("United States", 40.40, -80.02, 40.48, -79.92),
    "Boston": ("United States", 42.30, -71.12, 42.40, -71.00),
    "Seattle": ("United States", 47.54, -122.40, 47.66, -122.28),
    "Denver": ("United States", 39.68, -105.05, 39.80, -104.93),
    "Phoenix": ("United States", 33.38, -112.14, 33.52, -112.00),
    "Scottsdale": ("United States", 33.46, -111.95, 33.52, -111.87),
    "Tucson": ("United States", 32.18, -110.98, 32.26, -110.90),
    "Las Vegas": ("United States", 36.05, -115.24, 36.18, -115.10),
    "Washington DC": ("United States", 38.85, -77.10, 38.95, -76.96),
    "Baltimore": ("United States", 39.26, -76.65, 39.33, -76.57),
    "Detroit": ("United States", 42.28, -83.12, 42.40, -82.98),
    "Cleveland": ("United States", 41.44, -81.76, 41.55, -81.62),
    "Columbus": ("United States", 39.92, -83.05, 40.02, -82.93),
    "Cincinnati": ("United States", 39.06, -84.56, 39.16, -84.44),
    "Indianapolis": ("United States", 39.70, -86.20, 39.82, -86.08),
    "Minneapolis": ("United States", 44.92, -93.34, 45.02, -93.20),
    "St. Louis": ("United States", 38.56, -90.28, 38.68, -90.14),
    "Kansas City": ("United States", 38.98, -94.62, 39.10, -94.52),
    "Nashville": ("United States", 36.10, -86.86, 36.22, -86.72),
    "Memphis": ("United States", 35.10, -90.02, 35.18, -89.94),
    "New Orleans": ("United States", 29.92, -90.12, 30.00, -90.02),
    "Portland": ("United States", 45.46, -122.76, 45.58, -122.62),
    "Sacramento": ("United States", 38.54, -121.52, 38.62, -121.42),
    "Salt Lake City": ("United States", 40.72, -111.92, 40.80, -111.82),
    "Honolulu": ("United States", 21.24, -157.92, 21.36, -157.78),
    "Tampa": ("United States", 27.90, -82.52, 27.98, -82.42),
    "Orlando": ("United States", 28.48, -81.42, 28.58, -81.32),
    "Birmingham": ("United States", 33.46, -86.85, 33.54, -86.75),
    "Louisville": ("United States", 38.20, -85.80, 38.28, -85.70),
    "Oklahoma City": ("United States", 35.42, -97.58, 35.52, -97.46),
    "Albuquerque": ("United States", 35.04, -106.68, 35.14, -106.56),
    "Omaha": ("United States", 41.22, -96.05, 41.30, -95.93),
    "Buffalo": ("United States", 42.86, -78.90, 42.94, -78.82),
    "Hartford": ("United States", 41.72, -72.72, 41.80, -72.64),
    "Providence": ("United States", 41.78, -71.45, 41.86, -71.37),
    "Newark": ("United States", 40.70, -74.20, 40.78, -74.12),
    "Jersey City": ("United States", 40.70, -74.08, 40.76, -74.02),
    "Boise": ("United States", 43.58, -116.26, 43.66, -116.16),
    "Spokane": ("United States", 47.62, -117.48, 47.70, -117.36),
    "Des Moines": ("United States", 41.54, -93.66, 41.62, -93.56),
    "El Paso": ("United States", 31.74, -106.52, 31.82, -106.42),
    "Anchorage": ("United States", 61.18, -149.94, 61.24, -149.82),
    "Manhattan Diamond District": ("United States", 40.754, -73.988, 40.761, -73.978),
    "SoHo New York": ("United States", 40.720, -74.008, 40.730, -73.995),
    "Upper East Side": ("United States", 40.760, -73.975, 40.785, -73.950),
    "Brooklyn": ("United States", 40.620, -74.040, 40.740, -73.850),
    "Queens": ("United States", 40.700, -73.960, 40.800, -73.740),
    "Greenwich CT": ("United States", 41.010, -73.680, 41.080, -73.580),
    "Westport CT": ("United States", 41.130, -73.380, 41.160, -73.330),
    "Palm Beach": ("United States", 26.680, -80.060, 26.780, -80.030),
    "Palm Beach Gardens": ("United States", 26.800, -80.120, 26.860, -80.060),
    "Aventura": ("United States", 25.940, -80.160, 25.980, -80.120),
    "Coral Gables": ("United States", 25.700, -80.300, 25.760, -80.240),
    "Bal Harbour": ("United States", 25.880, -80.140, 25.900, -80.115),
    "Palm Springs": ("United States", 33.800, -116.560, 33.860, -116.500),
    "Palm Desert": ("United States", 33.700, -116.400, 33.760, -116.340),
    "Malibu": ("United States", 34.020, -118.800, 34.060, -118.640),
    "Palo Alto": ("United States", 37.420, -122.180, 37.460, -122.120),
    "San Jose": ("United States", 37.300, -121.920, 37.380, -121.840),
    "Walnut Creek": ("United States", 37.880, -122.080, 37.920, -122.040),
    "Bellevue": ("United States", 47.600, -122.220, 47.640, -122.160),
    "Short Hills": ("United States", 40.720, -74.350, 40.760, -74.300),
    "Paramus": ("United States", 40.940, -74.090, 40.980, -74.050),
    "White Plains": ("United States", 41.010, -73.790, 41.050, -73.740),
    "Aspen": ("United States", 39.170, -106.850, 39.210, -106.800),
    "Southampton": ("United States", 40.870, -72.420, 40.910, -72.360),
    "East Hampton": ("United States", 40.950, -72.220, 40.980, -72.160),
    "Bethesda": ("United States", 38.970, -77.130, 39.010, -77.080),
    "Alexandria VA": ("United States", 38.790, -77.080, 38.830, -77.040),
    "Chevy Chase": ("United States", 38.960, -77.090, 38.990, -77.060),
    "Winter Park": ("United States", 28.580, -81.370, 28.620, -81.320),
    "The Woodlands": ("United States", 30.140, -95.500, 30.200, -95.440),
    "Frisco TX": ("United States", 33.120, -96.860, 33.180, -96.780),
    "Paradise Valley": ("United States", 33.520, -111.980, 33.560, -111.920),
    "Manhasset": ("United States", 40.780, -73.720, 40.810, -73.670),
    "Carmel": ("United States", 36.540, -121.940, 36.570, -121.900),
    "Nantucket": ("United States", 41.260, -70.140, 41.300, -70.070),
    "Midtown Fifth Avenue": ("United States", 40.748, -73.990, 40.768, -73.970),
    "Lower East Side": ("United States", 40.712, -73.998, 40.728, -73.978),
    "Staten Island": ("United States", 40.560, -74.200, 40.650, -74.060),
    "Bronx": ("United States", 40.800, -73.940, 40.900, -73.820),
    "Hoboken": ("United States", 40.730, -74.050, 40.760, -74.020),
    "Great Neck": ("United States", 40.770, -73.750, 40.810, -73.710),
    "Garden City NY": ("United States", 40.710, -73.660, 40.740, -73.620),
    "Scarsdale": ("United States", 40.990, -73.810, 41.020, -73.770),
    "Stamford CT": ("United States", 41.040, -73.560, 41.080, -73.520),
    "New Haven": ("United States", 41.280, -72.950, 41.320, -72.900),
    "Newport RI": ("United States", 41.470, -71.330, 41.500, -71.290),
    "Wellesley": ("United States", 42.280, -71.320, 42.310, -71.270),
    "Cambridge MA": ("United States", 42.350, -71.140, 42.390, -71.080),
    "Ardmore PA": ("United States", 40.000, -75.310, 40.020, -75.270),
    "King of Prussia": ("United States", 40.080, -75.420, 40.110, -75.380),
    "Cherry Hill": ("United States", 39.910, -75.040, 39.950, -74.980),
    "Tysons VA": ("United States", 38.910, -77.250, 38.940, -77.200),
    "McLean VA": ("United States", 38.920, -77.200, 38.950, -77.160),
    "Arlington VA": ("United States", 38.860, -77.120, 38.900, -77.060),
    "Annapolis": ("United States", 38.960, -76.520, 39.000, -76.470),
    "Miami Beach": ("United States", 25.760, -80.150, 25.820, -80.120),
    "Brickell": ("United States", 25.750, -80.200, 25.775, -80.180),
    "Delray Beach": ("United States", 26.440, -80.090, 26.480, -80.050),
    "Jupiter FL": ("United States", 26.910, -80.120, 26.960, -80.070),
    "Naples Fifth Ave": ("United States", 26.130, -81.810, 26.150, -81.790),
    "St Petersburg FL": ("United States", 27.750, -82.680, 27.800, -82.620),
    "Fort Myers": ("United States", 26.620, -81.900, 26.670, -81.840),
    "Buckhead": ("United States", 33.830, -84.400, 33.870, -84.350),
    "Highland Park Dallas": ("United States", 32.810, -96.820, 32.850, -96.780),
    "River Oaks Houston": ("United States", 29.740, -95.440, 29.770, -95.400),
    "Galleria Houston": ("United States", 29.730, -95.480, 29.750, -95.450),
    "Cherry Creek Denver": ("United States", 39.710, -104.970, 39.730, -104.940),
    "Summerlin": ("United States", 36.160, -115.340, 36.200, -115.280),
    "Las Vegas Strip": ("United States", 36.100, -115.180, 36.140, -115.160),
    "Birmingham MI": ("United States", 42.530, -83.240, 42.560, -83.200),
    "Troy MI": ("United States", 42.560, -83.180, 42.600, -83.120),
    "Beachwood OH": ("United States", 41.460, -81.520, 41.490, -81.480),
    "Edina MN": ("United States", 44.880, -93.360, 44.910, -93.320),
    "Milwaukee": ("United States", 43.020, -87.940, 43.080, -87.880),
    "Nashville Green Hills": ("United States", 36.100, -86.830, 36.120, -86.800),
    "Santa Barbara": ("United States", 34.410, -119.720, 34.440, -119.680),
    "Montecito": ("United States", 34.420, -119.660, 34.450, -119.620),
    "Laguna Beach": ("United States", 33.520, -117.800, 33.560, -117.760),
    "Costa Mesa": ("United States", 33.660, -117.920, 33.700, -117.860),
    "Calabasas": ("United States", 34.140, -118.680, 34.170, -118.620),
    "Los Gatos": ("United States", 37.220, -121.990, 37.250, -121.950),
    "Burlingame": ("United States", 37.570, -122.370, 37.600, -122.340),
    "Mill Valley": ("United States", 37.890, -122.560, 37.920, -122.520),
    "Kirkland WA": ("United States", 47.660, -122.220, 47.700, -122.180),
    "Waikiki": ("United States", 21.270, -157.840, 21.290, -157.810),
    "Wailea": ("United States", 20.670, -156.450, 20.700, -156.430),
    "Bangkok Thonglor": ("Thailand", 13.720, 100.570, 13.740, 100.590),
    "Bangkok Phrom Phong": ("Thailand", 13.725, 100.565, 13.740, 100.580),
    "Yuen Long": ("Hong Kong", 22.440, 114.020, 22.455, 114.045),
    "Tuen Mun": ("Hong Kong", 22.385, 113.965, 22.405, 113.990),
    "Admiralty": ("Hong Kong", 22.275, 114.160, 22.282, 114.170),
    "Quarry Bay": ("Hong Kong", 22.283, 114.205, 22.293, 114.220),
    # Canada
    "Toronto": ("Canada", 43.62, -79.44, 43.70, -79.34),
    "Vancouver": ("Canada", 49.25, -123.16, 49.32, -123.08),
    "Montreal": ("Canada", 45.48, -73.60, 45.54, -73.54),
    "Calgary": ("Canada", 51.02, -114.10, 51.08, -114.02),
    "Ottawa": ("Canada", 45.40, -75.72, 45.44, -75.66),
    "Edmonton": ("Canada", 53.52, -113.54, 53.58, -113.46),
    "Winnipeg": ("Canada", 49.87, -97.18, 49.91, -97.12),
    "Halifax": ("Canada", 44.63, -63.60, 44.67, -63.55),
    "Victoria": ("Canada", 48.41, -123.38, 48.44, -123.34),
    # United Kingdom
    "London": ("United Kingdom", 51.49, -0.16, 51.54, -0.05),
    "Birmingham": ("United Kingdom", 52.46, -1.92, 52.50, -1.87),
    "Manchester": ("United Kingdom", 53.46, -2.26, 53.50, -2.21),
    "Leeds": ("United Kingdom", 53.78, -1.56, 53.82, -1.52),
    "Glasgow": ("United Kingdom", 55.85, -4.28, 55.88, -4.22),
    "Edinburgh": ("United Kingdom", 55.94, -3.22, 55.97, -3.17),
    "Liverpool": ("United Kingdom", 53.39, -3.00, 53.42, -2.96),
    "Bristol": ("United Kingdom", 51.44, -2.61, 51.47, -2.57),
    "Sheffield": ("United Kingdom", 53.37, -1.48, 53.40, -1.45),
    "Nottingham": ("United Kingdom", 52.94, -1.16, 52.97, -1.13),
    "Leicester": ("United Kingdom", 52.62, -1.15, 52.65, -1.11),
    "Cardiff": ("United Kingdom", 51.47, -3.19, 51.50, -3.15),
    "Belfast": ("United Kingdom", 54.58, -5.95, 54.61, -5.91),
    "Newcastle": ("United Kingdom", 54.96, -1.63, 54.99, -1.59),
    # Ireland
    "Dublin": ("Ireland", 53.32, -6.30, 53.37, -6.24),
    "Cork": ("Ireland", 51.88, -8.50, 51.91, -8.46),
    "Galway": ("Ireland", 53.26, -9.08, 53.29, -9.03),
    # Australia
    "Sydney": ("Australia", -33.90, 151.17, -33.83, 151.24),
    "Melbourne": ("Australia", -37.86, 144.93, -37.79, 145.01),
    "Brisbane": ("Australia", -27.49, 153.00, -27.44, 153.06),
    "Perth": ("Australia", -31.97, 115.83, -31.92, 115.89),
    "Adelaide": ("Australia", -34.95, 138.57, -34.90, 138.63),
    "Gold Coast": ("Australia", -28.05, 153.38, -27.99, 153.44),
    "Canberra": ("Australia", -35.30, 149.10, -35.26, 149.16),
    "Hobart": ("Australia", -42.90, 147.30, -42.86, 147.36),
    # New Zealand
    "Auckland": ("New Zealand", -36.88, 174.73, -36.82, 174.79),
    "Wellington": ("New Zealand", -41.31, 174.76, -41.27, 174.80),
    "Christchurch": ("New Zealand", -43.55, 172.60, -43.50, 172.66),
    # UAE / Gulf
    "Dubai": ("United Arab Emirates", 25.20, 55.26, 25.29, 55.33),
    "Abu Dhabi": ("United Arab Emirates", 24.46, 54.34, 24.50, 54.40),
    "Sharjah": ("United Arab Emirates", 25.33, 55.37, 25.37, 55.42),
    "Riyadh": ("Saudi Arabia", 24.66, 46.66, 24.74, 46.74),
    "Jeddah": ("Saudi Arabia", 21.50, 39.15, 21.58, 39.23),
    "Dammam": ("Saudi Arabia", 26.40, 50.06, 26.46, 50.12),
    "Doha": ("Qatar", 25.26, 51.50, 25.32, 51.56),
    "Kuwait City": ("Kuwait", 29.34, 47.95, 29.40, 48.01),
    "Manama": ("Bahrain", 26.20, 50.56, 26.24, 50.60),
    "Muscat": ("Oman", 23.58, 58.38, 23.62, 58.44),
    # Israel / Turkey
    "Tel Aviv": ("Israel", 32.05, 34.75, 32.10, 34.80),
    "Jerusalem": ("Israel", 31.76, 35.20, 31.80, 35.25),
    "Haifa": ("Israel", 32.80, 34.98, 32.84, 35.02),
    "Istanbul": ("Turkey", 41.00, 28.94, 41.06, 29.02),
    "Ankara": ("Turkey", 39.90, 32.83, 39.94, 32.89),
    "Izmir": ("Turkey", 38.41, 27.11, 38.45, 27.17),
    # India
    "Mumbai": ("India", 18.95, 72.81, 19.08, 72.90),
    "Delhi": ("India", 28.60, 77.18, 28.68, 77.26),
    "Bangalore": ("India", 12.94, 77.56, 13.00, 77.62),
    "Chennai": ("India", 13.04, 80.24, 13.10, 80.30),
    "Kolkata": ("India", 22.53, 88.32, 22.59, 88.38),
    "Hyderabad": ("India", 17.36, 78.44, 17.44, 78.52),
    "Jaipur": ("India", 26.90, 75.78, 26.94, 75.84),
    "Ahmedabad": ("India", 23.00, 72.54, 23.06, 72.60),
    "Surat": ("India", 21.18, 72.80, 21.22, 72.86),
    "Pune": ("India", 18.50, 73.83, 18.56, 73.89),
    "Kochi": ("India", 9.96, 76.26, 10.00, 76.31),
    "Coimbatore": ("India", 10.99, 76.94, 11.03, 76.99),
    "Chandigarh": ("India", 30.71, 76.76, 30.75, 76.81),
    "Lucknow": ("India", 26.82, 80.90, 26.88, 80.96),
    "Nagpur": ("India", 21.12, 79.06, 21.16, 79.12),
    "Indore": ("India", 22.70, 75.84, 22.74, 75.90),
    "Vadodara": ("India", 22.28, 73.16, 22.32, 73.22),
    "Rajkot": ("India", 22.28, 70.78, 22.32, 70.82),
    # Thailand
    "Bangkok": ("Thailand", 13.72, 100.50, 13.76, 100.56),
    "Bangkok Silom": ("Thailand", 13.718, 100.515, 13.732, 100.540),
    "Bangkok Yaowarat": ("Thailand", 13.735, 100.505, 13.750, 100.520),
    "Bangkok Pratunam": ("Thailand", 13.748, 100.535, 13.760, 100.555),
    "Bangkok Siam": ("Thailand", 13.742, 100.525, 13.752, 100.545),
    "Bangkok Sukhumvit": ("Thailand", 13.725, 100.555, 13.745, 100.590),
    "Bangkok Asok": ("Thailand", 13.735, 100.555, 13.748, 100.570),
    "Bangkok Charoen Krung": ("Thailand", 13.705, 100.510, 13.725, 100.525),
    "Bangkok Ratchada": ("Thailand", 13.760, 100.560, 13.780, 100.580),
    "Bangkok Sathorn": ("Thailand", 13.715, 100.525, 13.725, 100.545),
    "Bangkok Chatuchak": ("Thailand", 13.800, 100.545, 13.820, 100.575),
    "Chiang Mai": ("Thailand", 18.77, 98.98, 18.81, 99.02),
    "Phuket": ("Thailand", 7.86, 98.36, 7.90, 98.40),
    "Pattaya": ("Thailand", 12.92, 100.87, 12.96, 100.91),
    # Singapore / Malaysia / Indonesia / Philippines / Vietnam
    "Singapore": ("Singapore", 1.26, 103.79, 1.33, 103.88),
    "Kuala Lumpur": ("Malaysia", 3.11, 101.66, 3.17, 101.72),
    "Penang": ("Malaysia", 5.40, 100.30, 5.44, 100.34),
    "Johor Bahru": ("Malaysia", 1.46, 103.74, 1.50, 103.78),
    "Jakarta": ("Indonesia", -6.23, 106.79, -6.17, 106.85),
    "Surabaya": ("Indonesia", -7.28, 112.70, -7.24, 112.76),
    "Denpasar": ("Indonesia", -8.68, 115.19, -8.64, 115.25),
    "Bandung": ("Indonesia", -6.94, 107.58, -6.90, 107.64),
    "Manila": ("Philippines", 14.55, 120.96, 14.61, 121.02),
    "Cebu": ("Philippines", 10.29, 123.88, 10.33, 123.92),
    "Davao": ("Philippines", 7.05, 125.57, 7.09, 125.63),
    "Ho Chi Minh City": ("Vietnam", 10.74, 106.66, 10.80, 106.72),
    "Hanoi": ("Vietnam", 21.00, 105.82, 21.04, 105.88),
    "Da Nang": ("Vietnam", 16.03, 108.19, 16.07, 108.25),
    # Greater China
    "Hong Kong": ("Hong Kong", 22.25, 114.13, 22.34, 114.22),
    "Tsim Sha Tsui": ("Hong Kong", 22.293, 114.165, 22.305, 114.185),
    "Jordan Yau Ma Tei": ("Hong Kong", 22.305, 114.165, 22.320, 114.175),
    "Mong Kok": ("Hong Kong", 22.315, 114.165, 22.325, 114.175),
    "Central Hong Kong": ("Hong Kong", 22.275, 114.150, 22.288, 114.165),
    "Sheung Wan": ("Hong Kong", 22.282, 114.145, 22.290, 114.155),
    "Wan Chai": ("Hong Kong", 22.273, 114.168, 22.282, 114.185),
    "Causeway Bay": ("Hong Kong", 22.277, 114.180, 22.285, 114.195),
    "Hung Hom": ("Hong Kong", 22.295, 114.180, 22.310, 114.195),
    "North Point": ("Hong Kong", 22.288, 114.190, 22.298, 114.205),
    "Kowloon City": ("Hong Kong", 22.320, 114.185, 22.335, 114.200),
    "Sham Shui Po": ("Hong Kong", 22.325, 114.155, 22.335, 114.170),
    "Kwun Tong": ("Hong Kong", 22.310, 114.220, 22.320, 114.235),
    "Tsuen Wan": ("Hong Kong", 22.365, 114.110, 22.380, 114.125),
    "Sha Tin": ("Hong Kong", 22.375, 114.180, 22.390, 114.200),
    "Macau": ("Macau", 22.16, 113.52, 22.22, 113.58),
    "Shenzhen": ("China", 22.51, 114.02, 22.57, 114.10),
    "Shanghai": ("China", 31.20, 121.42, 31.27, 121.52),
    "Beijing": ("China", 39.88, 116.36, 39.95, 116.46),
    "Guangzhou": ("China", 23.10, 113.24, 23.16, 113.32),
    "Hangzhou": ("China", 30.24, 120.14, 30.30, 120.22),
    "Chengdu": ("China", 30.64, 104.04, 30.70, 104.12),
    "Taipei": ("Taiwan", 25.01, 121.49, 25.07, 121.55),
    "Kaohsiung": ("Taiwan", 22.60, 120.28, 22.64, 120.34),
    "Taichung": ("Taiwan", 24.13, 120.66, 24.17, 120.72),
    # Japan / Korea
    "Tokyo": ("Japan", 35.64, 139.67, 35.71, 139.75),
    "Osaka": ("Japan", 34.66, 135.48, 34.70, 135.54),
    "Kyoto": ("Japan", 34.99, 135.74, 35.03, 135.79),
    "Nagoya": ("Japan", 35.15, 136.88, 35.19, 136.94),
    "Yokohama": ("Japan", 35.44, 139.61, 35.48, 139.67),
    "Fukuoka": ("Japan", 33.57, 130.38, 33.61, 130.44),
    "Seoul": ("South Korea", 37.53, 126.95, 37.59, 127.03),
    "Busan": ("South Korea", 35.14, 129.04, 35.18, 129.10),
    "Incheon": ("South Korea", 37.44, 126.66, 37.48, 126.72),
    "Daegu": ("South Korea", 35.85, 128.56, 35.89, 128.62),
    # France / Monaco
    "Paris": ("France", 48.85, 2.30, 48.89, 2.37),
    "Lyon": ("France", 45.74, 4.81, 45.78, 4.87),
    "Marseille": ("France", 43.28, 5.35, 43.32, 5.40),
    "Nice": ("France", 43.69, 7.25, 43.72, 7.30),
    "Cannes": ("France", 43.54, 7.01, 43.57, 7.05),
    "Monaco": ("Monaco", 43.73, 7.41, 43.75, 7.44),
    # Italy
    "Milan": ("Italy", 45.45, 9.16, 45.49, 9.22),
    "Rome": ("Italy", 41.88, 12.46, 41.92, 12.52),
    "Florence": ("Italy", 43.76, 11.23, 43.79, 11.28),
    "Venice": ("Italy", 45.42, 12.31, 45.45, 12.36),
    "Turin": ("Italy", 45.05, 7.64, 45.09, 7.70),
    "Naples": ("Italy", 40.83, 14.23, 40.87, 14.29),
    "Bologna": ("Italy", 44.48, 11.32, 44.51, 11.37),
    "Genoa": ("Italy", 44.40, 8.90, 44.43, 8.95),
    "Verona": ("Italy", 45.43, 10.97, 45.46, 11.01),
    "Vicenza": ("Italy", 45.54, 11.52, 45.57, 11.57),
    # Switzerland / Austria / Germany
    "Geneva": ("Switzerland", 46.18, 6.12, 46.22, 6.17),
    "Zurich": ("Switzerland", 47.36, 8.51, 47.39, 8.56),
    "Basel": ("Switzerland", 47.54, 7.57, 47.57, 7.61),
    "Bern": ("Switzerland", 46.94, 7.42, 46.96, 7.46),
    "Lucerne": ("Switzerland", 47.04, 8.29, 47.06, 8.33),
    "Lugano": ("Switzerland", 46.00, 8.94, 46.02, 8.97),
    "St. Moritz": ("Switzerland", 46.49, 9.83, 46.51, 9.86),
    "Vienna": ("Austria", 48.19, 16.35, 48.23, 16.40),
    "Salzburg": ("Austria", 47.79, 13.03, 47.81, 13.07),
    "Graz": ("Austria", 47.06, 15.42, 47.09, 15.46),
    "Berlin": ("Germany", 52.49, 13.36, 52.54, 13.44),
    "Munich": ("Germany", 48.12, 11.54, 48.16, 11.60),
    "Frankfurt": ("Germany", 50.09, 8.65, 50.13, 8.70),
    "Hamburg": ("Germany", 53.53, 9.96, 53.57, 10.02),
    "Cologne": ("Germany", 50.92, 6.93, 50.95, 6.97),
    "Dusseldorf": ("Germany", 51.21, 6.76, 51.24, 6.80),
    "Stuttgart": ("Germany", 48.76, 9.15, 48.79, 9.20),
    "Dresden": ("Germany", 51.03, 13.71, 51.06, 13.76),
    "Leipzig": ("Germany", 51.32, 12.35, 51.35, 12.40),
    # Benelux
    "Antwerp": ("Belgium", 51.20, 4.38, 51.23, 4.43),
    "Brussels": ("Belgium", 50.83, 4.34, 50.86, 4.38),
    "Ghent": ("Belgium", 51.04, 3.70, 51.07, 3.74),
    "Bruges": ("Belgium", 51.20, 3.21, 51.22, 3.25),
    "Amsterdam": ("Netherlands", 52.35, 4.87, 52.38, 4.92),
    "Rotterdam": ("Netherlands", 51.90, 4.45, 51.93, 4.50),
    "The Hague": ("Netherlands", 52.06, 4.28, 52.09, 4.32),
    "Utrecht": ("Netherlands", 52.08, 5.10, 52.11, 5.14),
    "Eindhoven": ("Netherlands", 51.43, 5.45, 51.46, 5.49),
    "Luxembourg": ("Luxembourg", 49.60, 6.11, 49.63, 6.14),
    # Iberia
    "Madrid": ("Spain", 40.40, -3.73, 40.44, -3.68),
    "Barcelona": ("Spain", 41.37, 2.15, 41.41, 2.20),
    "Valencia": ("Spain", 39.45, -0.40, 39.48, -0.36),
    "Seville": ("Spain", 37.37, -6.01, 37.40, -5.97),
    "Bilbao": ("Spain", 43.25, -2.95, 43.28, -2.91),
    "Marbella": ("Spain", 36.50, -4.90, 36.53, -4.86),
    "Palma": ("Spain", 39.56, 2.63, 39.59, 2.67),
    "Lisbon": ("Portugal", 38.70, -9.16, 38.74, -9.11),
    "Porto": ("Portugal", 41.14, -8.63, 41.17, -8.59),
    # Greece / Cyprus / Malta
    "Athens": ("Greece", 37.96, 23.71, 38.00, 23.76),
    "Thessaloniki": ("Greece", 40.62, 22.93, 40.65, 22.97),
    "Nicosia": ("Cyprus", 35.16, 33.34, 35.19, 33.38),
    "Limassol": ("Cyprus", 34.67, 33.02, 34.70, 33.06),
    "Valletta": ("Malta", 35.89, 14.50, 35.91, 14.52),
    # Nordics
    "Copenhagen": ("Denmark", 55.66, 12.54, 55.69, 12.59),
    "Aarhus": ("Denmark", 56.14, 10.18, 56.17, 10.22),
    "Stockholm": ("Sweden", 59.31, 18.04, 59.35, 18.10),
    "Gothenburg": ("Sweden", 57.69, 11.94, 57.72, 11.99),
    "Malmo": ("Sweden", 55.59, 12.98, 55.61, 13.02),
    "Oslo": ("Norway", 59.89, 10.72, 59.93, 10.78),
    "Bergen": ("Norway", 60.37, 5.30, 60.40, 5.35),
    "Helsinki": ("Finland", 60.15, 24.92, 60.19, 24.98),
    "Reykjavik": ("Iceland", 64.13, -21.94, 64.16, -21.88),
    # Central / Eastern Europe
    "Warsaw": ("Poland", 52.21, 20.98, 52.25, 21.04),
    "Krakow": ("Poland", 50.04, 19.92, 50.07, 19.96),
    "Gdansk": ("Poland", 54.34, 18.63, 54.37, 18.67),
    "Wroclaw": ("Poland", 51.09, 17.02, 51.12, 17.06),
    "Prague": ("Czechia", 50.07, 14.40, 50.10, 14.45),
    "Brno": ("Czechia", 49.18, 16.58, 49.21, 16.62),
    "Budapest": ("Hungary", 47.48, 19.03, 47.52, 19.08),
    "Bucharest": ("Romania", 44.42, 26.08, 44.46, 26.13),
    "Cluj-Napoca": ("Romania", 46.76, 23.58, 46.79, 23.62),
    "Sofia": ("Bulgaria", 42.68, 23.30, 42.71, 23.35),
    "Zagreb": ("Croatia", 45.79, 15.95, 45.82, 16.00),
    "Split": ("Croatia", 43.50, 16.43, 43.52, 16.47),
    "Dubrovnik": ("Croatia", 42.63, 18.09, 42.65, 18.12),
    "Belgrade": ("Serbia", 44.80, 20.44, 44.83, 20.49),
    "Ljubljana": ("Slovenia", 46.04, 14.49, 46.07, 14.53),
    "Bratislava": ("Slovakia", 48.13, 17.09, 48.16, 17.14),
    "Moscow": ("Russia", 55.74, 37.58, 55.78, 37.66),
    "Saint Petersburg": ("Russia", 59.92, 30.28, 59.96, 30.36),
    "Kyiv": ("Ukraine", 50.43, 30.49, 50.47, 30.55),
    "Odesa": ("Ukraine", 46.46, 30.70, 46.49, 30.76),
    "Lviv": ("Ukraine", 49.82, 23.98, 49.85, 24.03),
    "Tallinn": ("Estonia", 59.42, 24.72, 59.45, 24.77),
    "Riga": ("Latvia", 56.93, 24.08, 56.96, 24.14),
    "Vilnius": ("Lithuania", 54.67, 25.25, 54.70, 25.30),
    # Africa
    "Johannesburg": ("South Africa", -26.22, 28.02, -26.13, 28.08),
    "Sandton": ("South Africa", -26.12, 28.03, -26.08, 28.08),
    "Cape Town": ("South Africa", -33.94, 18.40, -33.90, 18.45),
    "Durban": ("South Africa", -29.87, 31.00, -29.83, 31.06),
    "Pretoria": ("South Africa", -25.77, 28.16, -25.73, 28.22),
    "Lagos": ("Nigeria", 6.43, 3.40, 6.48, 3.46),
    "Abuja": ("Nigeria", 9.04, 7.46, 9.08, 7.52),
    "Nairobi": ("Kenya", -1.30, 36.79, -1.26, 36.85),
    "Mombasa": ("Kenya", -4.06, 39.65, -4.03, 39.69),
    "Cairo": ("Egypt", 30.02, 31.20, 30.08, 31.28),
    "Alexandria": ("Egypt", 31.18, 29.90, 31.22, 29.96),
    "Casablanca": ("Morocco", 33.57, -7.63, 33.61, -7.57),
    "Marrakech": ("Morocco", 31.61, -8.02, 31.65, -7.97),
    "Rabat": ("Morocco", 34.00, -6.86, 34.04, -6.81),
    "Tunis": ("Tunisia", 36.78, 10.16, 36.82, 10.22),
    "Accra": ("Ghana", 5.54, -0.22, 5.58, -0.17),
    "Addis Ababa": ("Ethiopia", 8.99, 38.72, 9.03, 38.78),
    "Dar es Salaam": ("Tanzania", -6.81, 39.26, -6.77, 39.30),
    "Port Louis": ("Mauritius", -20.18, 57.49, -20.15, 57.52),
    # Latin America
    "Sao Paulo": ("Brazil", -23.57, -46.67, -23.53, -46.61),
    "Rio de Janeiro": ("Brazil", -22.93, -43.20, -22.89, -43.15),
    "Belo Horizonte": ("Brazil", -19.94, -43.95, -19.90, -43.90),
    "Brasilia": ("Brazil", -15.81, -47.90, -15.77, -47.85),
    "Salvador": ("Brazil", -13.01, -38.52, -12.97, -38.47),
    "Curitiba": ("Brazil", -25.45, -49.30, -25.41, -49.24),
    "Porto Alegre": ("Brazil", -30.05, -51.24, -30.01, -51.18),
    "Recife": ("Brazil", -8.07, -34.90, -8.03, -34.86),
    "Fortaleza": ("Brazil", -3.75, -38.55, -3.71, -38.49),
    "Mexico City": ("Mexico", 19.40, -99.18, 19.46, -99.10),
    "Guadalajara": ("Mexico", 20.65, -103.38, 20.70, -103.32),
    "Monterrey": ("Mexico", 25.65, -100.34, 25.70, -100.28),
    "Cancun": ("Mexico", 21.14, -86.85, 21.18, -86.80),
    "Puebla": ("Mexico", 19.02, -98.22, 19.06, -98.17),
    "Merida": ("Mexico", 20.96, -89.64, 20.99, -89.60),
    "Tijuana": ("Mexico", 32.51, -117.04, 32.54, -117.00),
    "Buenos Aires": ("Argentina", -34.62, -58.42, -34.58, -58.36),
    "Cordoba": ("Argentina", -31.43, -64.21, -31.40, -64.16),
    "Rosario": ("Argentina", -32.97, -60.66, -32.94, -60.61),
    "Santiago": ("Chile", -33.46, -70.66, -33.42, -70.60),
    "Valparaiso": ("Chile", -33.05, -71.63, -33.02, -71.59),
    "Bogota": ("Colombia", 4.59, -74.09, 4.63, -74.04),
    "Medellin": ("Colombia", 6.22, -75.59, 6.26, -75.54),
    "Cali": ("Colombia", 3.41, -76.55, 3.45, -76.50),
    "Cartagena": ("Colombia", 10.40, -75.52, 10.43, -75.48),
    "Lima": ("Peru", -12.07, -77.05, -12.03, -77.00),
    "Cusco": ("Peru", -13.53, -71.98, -13.50, -71.95),
    "Quito": ("Ecuador", -0.23, -78.52, -0.19, -78.48),
    "Guayaquil": ("Ecuador", -2.19, -79.90, -2.15, -79.86),
    "Caracas": ("Venezuela", 10.48, -66.90, 10.51, -66.86),
    "Montevideo": ("Uruguay", -34.91, -56.18, -34.88, -56.14),
    "Asuncion": ("Paraguay", -25.30, -57.64, -25.27, -57.60),
    "La Paz": ("Bolivia", -16.51, -68.16, -16.48, -68.12),
    "San Jose CR": ("Costa Rica", 9.92, -84.10, 9.95, -84.06),
    "Panama City": ("Panama", 8.97, -79.54, 9.00, -79.50),
    "Guatemala City": ("Guatemala", 14.60, -90.53, 14.64, -90.49),
    "Santo Domingo": ("Dominican Republic", 18.46, -69.94, 18.49, -69.90),
    "Punta Cana": ("Dominican Republic", 18.56, -68.40, 18.60, -68.36),
    "San Juan": ("Puerto Rico", 18.44, -66.08, 18.47, -66.04),
    "Havana": ("Cuba", 23.12, -82.39, 23.15, -82.35),
    "Kingston": ("Jamaica", 17.99, -76.80, 18.02, -76.76),
    "Port of Spain": ("Trinidad and Tobago", 10.65, -61.52, 10.68, -61.49),
    "Nassau": ("Bahamas", 25.06, -77.36, 25.09, -77.32),
    "Bridgetown": ("Barbados", 13.09, -59.62, 13.12, -59.59),
    "Oranjestad": ("Aruba", 12.51, -70.03, 12.54, -70.00),
    "Willemstad": ("Curacao", 12.10, -68.94, 12.13, -68.91),
    "Hamilton": ("Bermuda", 32.29, -64.79, 32.31, -64.77),
    "George Town": ("Cayman Islands", 19.28, -81.39, 19.31, -81.36),
    # Global expansion cities (2026-12-04)
    "Tokyo": ("Japan", 35.63, 139.68, 35.74, 139.82),
    "Osaka": ("Japan", 34.65, 135.46, 34.72, 135.55),
    "Seoul": ("South Korea", 37.50, 126.94, 37.58, 127.06),
    "Busan": ("South Korea", 35.10, 129.03, 35.16, 129.10),
    "Taipei": ("Taiwan", 25.01, 121.50, 25.08, 121.57),
    "Kuala Lumpur": ("Malaysia", 3.12, 101.67, 3.18, 101.72),
    "Jakarta": ("Indonesia", -6.24, 106.78, -6.16, 106.86),
    "Manila": ("Philippines", 14.55, 120.96, 14.62, 121.03),
    "Ho Chi Minh City": ("Vietnam", 10.75, 106.68, 10.80, 106.72),
    "Riyadh": ("Saudi Arabia", 24.67, 46.66, 24.73, 46.72),
    "Jeddah": ("Saudi Arabia", 21.50, 39.14, 21.56, 39.20),
    "Doha": ("Qatar", 25.27, 51.50, 25.31, 51.55),
    "Kuwait City": ("Kuwait", 29.35, 47.96, 29.39, 48.01),
    "Manama": ("Bahrain", 26.20, 50.56, 26.23, 50.60),
    "Muscat": ("Oman", 23.58, 58.37, 23.62, 58.44),
    "Cape Town": ("South Africa", -33.95, 18.38, -33.90, 18.45),
    "Johannesburg": ("South Africa", -26.22, 28.01, -26.13, 28.08),
    "Sao Paulo": ("Brazil", -23.62, -46.72, -23.52, -46.58),
    "Rio de Janeiro": ("Brazil", -22.98, -43.24, -22.89, -43.15),
    "Mexico City": ("Mexico", 19.38, -99.20, 19.46, -99.10),
    "Warsaw": ("Poland", 52.20, 20.95, 52.28, 21.03),
    "Stockholm": ("Sweden", 59.30, 18.02, 59.36, 18.10),
    "Copenhagen": ("Denmark", 55.66, 12.52, 55.70, 12.60),
    "Oslo": ("Norway", 59.89, 10.70, 59.93, 10.79),
    "Lisbon": ("Portugal", 38.70, -9.18, 38.75, -9.11),
    "Athens": ("Greece", 37.96, 23.70, 38.01, 23.76),
    "Prague": ("Czechia", 50.06, 14.39, 50.10, 14.47),
    "Moscow": ("Russia", 55.73, 37.58, 55.78, 37.66),
    "Kyiv": ("Ukraine", 50.42, 30.48, 50.47, 30.55),
    "Cairo": ("Egypt", 30.02, 31.20, 30.07, 31.27),
    "Casablanca": ("Morocco", 33.56, -7.65, 33.61, -7.58),
    "Lagos": ("Nigeria", 6.42, 3.38, 6.48, 3.46),
    "Nairobi": ("Kenya", -1.31, 36.79, -1.27, 36.86),
    "Zurich": ("Switzerland", 47.36, 8.50, 47.39, 8.56),
    "Geneva": ("Switzerland", 46.19, 6.12, 46.22, 6.17),
    "Munich": ("Germany", 48.11, 11.53, 48.17, 11.62),
    "Frankfurt": ("Germany", 50.09, 8.63, 50.13, 8.72),
    "Hamburg": ("Germany", 53.53, 9.95, 53.58, 10.03),
    "Vienna": ("Austria", 48.18, 16.33, 48.23, 16.40),
    "Barcelona": ("Spain", 41.37, 2.14, 41.42, 2.20),
    "Madrid": ("Spain", 40.40, -3.73, 40.45, -3.66),
    "Milan": ("Italy", 45.44, 9.16, 45.50, 9.23),
    "Rome": ("Italy", 41.87, 12.45, 41.93, 12.52),
    "Antwerp": ("Belgium", 51.20, 4.38, 51.24, 4.43),
    "Brussels": ("Belgium", 50.82, 4.33, 50.87, 4.40),
    "Amsterdam": ("Netherlands", 52.35, 4.86, 52.39, 4.92),
    "Paris": ("France", 48.83, 2.30, 48.88, 2.38),
    "Lyon": ("France", 45.74, 4.82, 45.78, 4.87),
    "Manchester": ("United Kingdom", 53.46, -2.26, 53.49, -2.21),
    "Birmingham": ("United Kingdom", 52.46, -1.92, 52.49, -1.87),
    "Toronto": ("Canada", 43.63, -79.42, 43.68, -79.34),
    "Vancouver": ("Canada", 49.25, -123.14, 49.29, -123.09),
    "Melbourne": ("Australia", -37.83, 144.94, -37.79, 145.01),
    "Sydney": ("Australia", -33.89, 151.18, -33.84, 151.24),
    "Bangkok": ("Thailand", 13.72, 100.50, 13.77, 100.56),
    "Singapore": ("Singapore", 1.28, 103.83, 1.31, 103.87),
    "Mumbai": ("India", 18.93, 72.81, 18.98, 72.88),
    "Delhi": ("India", 28.60, 77.18, 28.66, 77.25),
    "Jaipur": ("India", 26.89, 75.76, 26.94, 75.82),
    "Dubai": ("United Arab Emirates", 25.24, 55.26, 25.28, 55.31),
    "Abu Dhabi": ("United Arab Emirates", 24.45, 54.34, 24.49, 54.40),
}

# Big chains and mass-market brands: not the independent-trade ICP.
CHAIN_PATTERNS = [
    "chow tai fook", "lukfook", "luk fook", "chow sang sang", "tsl",
    "周大福", "六福", "周生生", "謝瑞麟", "謝氏", "emperor", "英皇",
    "pandora", "swarovski", "cartier", "tiffany", "bulgari", "bvlgari",
    "van cleef", "chopard", "harry winston", "graff", "piaget", "chaumet",
    "boucheron", "dior", "chanel", "gucci", "hermes", "hermès", "louis vuitton",
    "rolex", "omega", "rado", "tissot", "longines", "tag heuer", "seiko",
    "citizen", "casio", "fossil", "daniel wellington", "garmin", "amplitude",
    "mabelle", "css", "gold trade-in", "收金", "當舖", "pawn",
    # Indian retail chains
    "tanishq", "bluestone", "caratlane", "zoya", "kalyan", "malabar",
    "joyalukkas", "joy alukkas", "pc jeweller", "senco", "khazana",
    "reliance jewels", "damas", "liali", "gitanjali",
    # International chains
    "h. stern", "h stern", "signet", "zales", "kay jewelers", "kay jewelry",
    "jared", "helzberg", "peoples jewellers", "peoples jewelers",
    "fred meyer jewelers", "diamonds direct", "reeds jewelers",
    "blue nile", "brilliant earth", "mejuri", "gorjana", "kendra scott",
    "al romaizan", "dhamani", "la putri", "mouawad",
]

# A shop must look like a jeweller (not a pure watch brand) to be kept.
JEWELLER_WORDS = [
    "jewel", "gem", "diamond", "gold", "goldsmith", "atelier", "珠寶", "珠",
    "金行", "鑽", "寶石", "首飾", "jewels", "jwlr",
]

# Names that are clearly not businesses (people, gifts shops, junk).
JUNK_WORDS = [
    "gifts center", "gift centre", "hussein", "eye candy", "jovial",
    "apprais", "engrav", "costume", "watch repair", "tattoo", "salon",
    "spa", "restaurant", "hotel", "casino", "trade-in", "cash for gold",
    "residence", "residences", "condo", "apartment", "booking",
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def overpass_query(bbox: tuple[float, float, float, float]) -> str:
    s, w, n, e = bbox
    box = f"{s},{w},{n},{e}"
    return f"""
[out:json][timeout:90];
(
  node["shop"="jewelry"]({box});
  way["shop"="jewelry"]({box});
  node["shop"="watches"]({box});
  way["shop"="watches"]({box});
  node["craft"="jeweller"]({box});
  way["craft"="jeweller"]({box});
  node["shop"="gold"]({box});
  way["shop"="gold"]({box});
  node["shop"="gems"]({box});
  way["shop"="gems"]({box});
  node["craft"="goldsmith"]({box});
  way["craft"="goldsmith"]({box});
  node["shop"="pawnbroker"]({box});
  way["shop"="pawnbroker"]({box});
);
out center tags;
"""


MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.osm.ch/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
]
HEADERS = {"User-Agent": "ColourDiam-prospect-research/1.0 (sales@colourdiam.com)"}


def fetch_query(q: str, timeout: int = 90) -> list[dict] | None:
    """POST an Overpass query. None means every mirror failed."""
    empty_ok = None
    for url in MIRRORS:
        for attempt in range(2):
            try:
                r = httpx.post(url, data={"data": q}, headers=HEADERS,
                               timeout=timeout)
                if r.status_code == 200:
                    elements = r.json().get("elements", [])
                    if elements:
                        return elements
                    empty_ok = []
                    print(f"    {url} -> 200 empty, trying next", file=sys.stderr)
                    break
                print(f"    {url} -> HTTP {r.status_code}", file=sys.stderr)
            except Exception as e:  # noqa: BLE001 - network flakiness is expected
                print(f"    {url} -> {type(e).__name__}", file=sys.stderr)
            time.sleep(3)
    return empty_ok


def fetch(bbox: tuple[float, float, float, float]) -> list[dict] | None:
    """Return OSM elements, or None when every mirror failed (so the caller
    does not mark the city done and it retries next run).

    A 200 with zero elements is treated as a miss (regional extract or a
    drained instance) and the next mirror is tried. Only an empty result
    from every reachable planet mirror is accepted as truly empty.
    """
    return fetch_query(overpass_query(bbox), timeout=90)


def is_chain(name: str) -> bool:
    low = name.lower()
    return any(p in low for p in CHAIN_PATTERNS) or any(j in low for j in JUNK_WORDS)


def is_jeweller(name: str, tags: dict) -> bool:
    """Keep jewellery shops; drop pure watch dealers and unrelated brands."""
    shop = tags.get("shop") or ""
    craft = tags.get("craft") or ""
    if shop in {"jewelry", "gems", "gold"} or craft in {"jeweller", "goldsmith"}:
        return True
    low = name.lower()
    return any(w in low for w in JEWELLER_WORDS)


def too_similar(key: str, seen: set[str], threshold: float = 0.86) -> bool:
    """Catch near-duplicates like 'Mariane' vs 'Marianes'."""
    from difflib import SequenceMatcher
    for other in seen:
        if key == other:
            return True
        if abs(len(key) - len(other)) > 6:
            continue
        if SequenceMatcher(None, key, other).ratio() >= threshold:
            return True
    return False



def pick(tags: dict, *keys: str) -> str:
    for k in keys:
        v = tags.get(k)
        if v:
            return v.strip()
    return ""


def company_name(tags: dict) -> str:
    return pick(tags, "name:en", "name", "brand", "operator")


def address(tags: dict) -> str:
    parts = [
        pick(tags, "addr:housenumber"), pick(tags, "addr:street"),
        pick(tags, "addr:district", "addr:suburb"),
        pick(tags, "addr:city"),
    ]
    joined = ", ".join(p for p in parts if p)
    return joined or pick(tags, "address")


def website(tags: dict) -> str:
    return pick(tags, "website", "contact:website", "url")


def email(tags: dict) -> str:
    return pick(tags, "email", "contact:email")


def phone(tags: dict) -> str:
    return pick(tags, "phone", "contact:phone", "contact:mobile")


def instagram(tags: dict) -> str:
    ig = pick(tags, "contact:instagram", "instagram")
    if ig:
        return ig.lstrip("@").rstrip("/").split("/")[-1]
    url = website(tags)
    m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", url)
    return m.group(1) if m else ""


def normalise(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


GENERIC_SUFFIXES = [
    "watchandjewelry", "watchandjewellery", "watchesandjewellery",
    "watchesandjewelry", "finejewelry", "finejewellery", "jewellery",
    "jewelry", "jewellers", "jewelers", "jeweller", "jeweler", "jewels",
    "jewel", "goldsmith", "companylimited", "limited", "ltd", "company",
    "and", "the", "co",
]


def core_name(name: str) -> str:
    """Strip generic trade words so 'Mariane Jewellery' ~ 'Mariane's Watch and Jewelry'."""
    key = normalise(name)
    changed = True
    while changed:
        changed = False
        for suffix in GENERIC_SUFFIXES:
            if key.endswith(suffix) and len(key) > len(suffix):
                key = key[: -len(suffix)]
                changed = True
    return key


def phone_key(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return digits[-8:] if len(digits) >= 8 else digits



def load_existing(path: Path) -> tuple[list[list[str]], set[str], set[str], set[str]]:
    if not path.is_file():
        return [], set(), set(), set()
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    names, emails, phones = set(), set(), set()
    for row in rows[1:]:
        if len(row) > COL_COMPANY and row[COL_COMPANY].strip():
            names.add(core_name(row[COL_COMPANY]))
        if len(row) > COL_EMAIL and row[COL_EMAIL].strip():
            emails.add(row[COL_EMAIL].strip().lower())
        if len(row) > COL_PHONE and row[COL_PHONE].strip():
            phones.add(phone_key(row[COL_PHONE]))
    return rows, names, emails, phones


ISO_AREAS: dict[str, str] = {
    "US": "United States",
    "HK": "Hong Kong",
    "TH": "Thailand",
    "GB": "United Kingdom",
    "AE": "United Arab Emirates",
    "SG": "Singapore",
    "IN": "India",
    "IT": "Italy",
    "FR": "France",
    "DE": "Germany",
    "CH": "Switzerland",
    "BE": "Belgium",
    "ES": "Spain",
    "NL": "Netherlands",
    "CA": "Canada",
    "AU": "Australia",
    "JP": "Japan",
    "KR": "South Korea",
    "TW": "Taiwan",
    "MY": "Malaysia",
    "ID": "Indonesia",
    "PH": "Philippines",
    "VN": "Vietnam",
    "SA": "Saudi Arabia",
    "QA": "Qatar",
    "KW": "Kuwait",
    "BH": "Bahrain",
    "OM": "Oman",
    "TR": "Turkey",
    "IL": "Israel",
    "ZA": "South Africa",
    "BR": "Brazil",
    "MX": "Mexico",
    "AT": "Austria",
    "IE": "Ireland",
    "NZ": "New Zealand",
    "PL": "Poland",
    "SE": "Sweden",
    "DK": "Denmark",
    "NO": "Norway",
    "PT": "Portugal",
    "GR": "Greece",
    "CZ": "Czechia",
    "RU": "Russia",
    "UA": "Ukraine",
    "EG": "Egypt",
    "MA": "Morocco",
    "NG": "Nigeria",
    "KE": "Kenya",
}


def overpass_contact_query(iso: str) -> str:
    """Jewellery shops in one country that already publish email or website."""
    return f"""
[out:json][timeout:180];
area["ISO3166-1"="{iso}"][admin_level=2]->.a;
(
  nwr["shop"="jewelry"]["email"](area.a);
  nwr["shop"="jewelry"]["contact:email"](area.a);
  nwr["craft"="jeweller"]["email"](area.a);
  nwr["craft"="goldsmith"]["email"](area.a);
  nwr["shop"="gems"]["email"](area.a);
  nwr["shop"="jewelry"]["website"](area.a);
  nwr["shop"="jewelry"]["contact:website"](area.a);
  nwr["craft"="jeweller"]["website"](area.a);
  nwr["craft"="goldsmith"]["website"](area.a);
  nwr["shop"="gems"]["website"](area.a);
  nwr["shop"="jewelry"]["phone"](area.a);
  nwr["craft"="jeweller"]["phone"](area.a);
);
out center tags;
"""


def rows_from_elements(elements: list[dict], country: str, city_fallback: str,
                       seen_names: set[str], seen_emails: set[str],
                       seen_phones: set[str], require_email: bool,
                       limit: int) -> list[list[str]]:
    rows: list[list[str]] = []
    for el in elements:
        tags = el.get("tags", {})
        name = company_name(tags)
        if not name or is_chain(name) or not is_jeweller(name, tags):
            continue
        em = email(tags)
        ph = phone(tags)
        web = website(tags)
        if not (em or ph or web):
            continue
        if require_email and not em:
            continue
        key = core_name(name)
        pk = phone_key(ph) if ph else ""
        if (too_similar(key, seen_names)
                or (em and em.lower() in seen_emails)
                or (pk and pk in seen_phones)):
            continue
        seen_names.add(key)
        if em:
            seen_emails.add(em.lower())
        if pk:
            seen_phones.add(pk)
        city = pick(tags, "addr:city", "addr:suburb") or city_fallback
        rows.append(["", "", name, country, city, address(tags), em, ph,
                     instagram(tags), web])
        if limit and len(rows) >= limit:
            break
    return rows


def collect_city(city: str, country: str, bbox: tuple[float, float, float, float],
                 seen_names: set[str], seen_emails: set[str],
                 seen_phones: set[str], require_email: bool,
                 limit: int) -> list[list[str]] | None:
    """Return new, deduped rows for one city (does not touch the CSV).

    Returns None when every mirror failed, so the caller knows not to mark the
    city done and it will be retried next run.
    """
    print(f"  {city}: querying OSM ...", file=sys.stderr)
    elements = fetch(bbox)
    if elements is None:
        print("    (all mirrors failed; will retry next run)", file=sys.stderr)
        return None
    print(f"    {len(elements)} raw elements", file=sys.stderr)
    return rows_from_elements(elements, country, city, seen_names, seen_emails,
                              seen_phones, require_email, limit)


def append_rows(csv_path: Path, rows: list[list[str]], next_no: int) -> int:
    """Append rows with sequential sr no; return the new next number."""
    write_header = not csv_path.is_file() or csv_path.stat().st_size == 0
    for row in rows:
        row[0] = str(next_no)
        next_no += 1
    with csv_path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(HEADER)
        w.writerows(rows)
    return next_no


def main() -> None:
    ap = argparse.ArgumentParser(description="Discover independent jewellers from OSM.")
    ap.add_argument("--city", action="append", help="City to query (repeatable)")
    ap.add_argument("--country", action="append",
                    help="Only cities in this country (repeatable)")
    ap.add_argument("--limit", type=int, default=0, help="Max new rows to add")
    ap.add_argument("--require-email", action="store_true",
                    help="Only keep shops that publish an email")
    ap.add_argument("--csv", default=str(CSV_PATH), help="Prospect CSV to extend")
    ap.add_argument("--progress", default=str(PROGRESS_PATH),
                    help="File recording cities already queried (for resuming)")
    ap.add_argument("--reset-progress", action="store_true",
                    help="Clear the progress file and start over")
    ap.add_argument("--dry-run", action="store_true", help="Print without writing")
    ap.add_argument("--iso", action="append",
                    help="Country-wide Overpass pull by ISO3166-1 (US, HK, TH)")
    args = ap.parse_args()

    if args.reset_progress and Path(args.progress).exists():
        Path(args.progress).unlink()

    csv_path = Path(args.csv)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1
    total = 0

    if args.iso:
        unknown_iso = [c for c in args.iso if c.upper() not in ISO_AREAS]
        if unknown_iso:
            sys.exit(f"\n  Unknown ISO: {', '.join(unknown_iso)}\n"
                     f"  Known: {', '.join(ISO_AREAS)}\n")
        for iso in args.iso:
            iso = iso.upper()
            country = ISO_AREAS[iso]
            print(f"  {country} ({iso}): country-wide contact shops ...",
                  file=sys.stderr)
            remaining = (args.limit - total) if args.limit else 0
            elements = fetch_query(overpass_contact_query(iso), timeout=180)
            if elements is None:
                print("    (all mirrors failed; will retry next run)",
                      file=sys.stderr)
                continue
            print(f"    {len(elements)} raw elements", file=sys.stderr)
            rows = rows_from_elements(
                elements, country, "", seen_names, seen_emails, seen_phones,
                args.require_email, remaining)
            if rows:
                print(f"    +{len(rows)} new:")
                for row in rows:
                    print(f"      {row[COL_COMPANY]:<34} {row[3]:<18} "
                          f"{row[COL_EMAIL] or row[COL_PHONE] or row[5]}")
                if not args.dry_run:
                    next_no = append_rows(csv_path, rows, next_no)
                total += len(rows)
            else:
                print("    (nothing new)", file=sys.stderr)
            if args.limit and total >= args.limit:
                break
            time.sleep(2)
        if total == 0:
            print("\n  No new prospects found.", file=sys.stderr)
            return
        if args.dry_run:
            print(f"\n  {total} new prospect(s) (dry run; nothing written)")
        else:
            print(f"\n  Appended {total} new prospect(s) to {csv_path}")
        return

    if args.city:
        cities = args.city
    elif args.country:
        wanted = {c.lower() for c in args.country}
        cities = [c for c, v in CITIES.items() if v[0].lower() in wanted]
    else:
        cities = list(CITIES)
    unknown = [c for c in cities if c not in CITIES]
    if unknown:
        sys.exit(f"\n  Unknown city: {', '.join(unknown)}\n"
                 f"  Known: {', '.join(CITIES)}\n")

    # Skip cities already done, so a long run can resume after a crash.
    progress_path = Path(args.progress)
    done = set()
    if progress_path.is_file() and not args.city:
        done = {line.strip() for line in progress_path.read_text().splitlines()}
        cities = [c for c in cities if c not in done]
        if done:
            print(f"  Resuming: {len(done)} cities already done, "
                  f"{len(cities)} left.", file=sys.stderr)

    for city in cities:
        country, *bbox = CITIES[city]
        remaining = (args.limit - total) if args.limit else 0
        rows = collect_city(city, country, tuple(bbox), seen_names, seen_emails,
                            seen_phones, args.require_email, remaining)
        if rows is None:
            # Mirror failure: leave the city out of the progress file so the
            # next run retries it.
            continue
        if rows:
            print(f"    +{len(rows)} new:")
            for row in rows:
                print(f"      {row[COL_COMPANY]:<34} {row[3]:<18} "
                      f"{row[COL_EMAIL] or row[COL_PHONE] or row[5]}")
            if not args.dry_run:
                next_no = append_rows(csv_path, rows, next_no)
            total += len(rows)
        else:
            print("    (nothing new)", file=sys.stderr)
        if not args.dry_run:
            with progress_path.open("a", encoding="utf-8") as f:
                f.write(city + "\n")
        if args.limit and total >= args.limit:
            break
        time.sleep(2)

    if total == 0:
        print("\n  No new prospects found.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {total} new prospect(s) (dry run; nothing written)")
    else:
        print(f"\n  Appended {total} new prospect(s) to {csv_path}")


if __name__ == "__main__":
    main()
