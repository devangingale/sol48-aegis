import rasterio
import numpy as np
import matplotlib.pyplot as plt

slope_file = "slope_jezero.tif"
output_file = "traversability_jezero.tif"

with rasterio.open(slope_file) as src:

    slope = src.read(1).astype(float)

    profile = src.profile.copy()

    nodata = src.nodata

    # Convert NoData to NaN
    if nodata is not None:
        slope[slope == nodata] = np.nan


# Create score map
score = np.full(slope.shape, np.nan)

# Easy
score[(slope >= 0) & (slope < 5)] = 100

# Moderate
score[(slope >= 5) & (slope < 15)] = 70

# Difficult
score[(slope >= 15) & (slope < 20)] = 30

# Avoid
score[slope >= 20] = 0


# Save GeoTIFF
profile.update(
    dtype="float32",
    count=1,
    nodata=-9999,
    compress="lzw"
)

score_output = np.where(
    np.isnan(score),
    -9999,
    score
).astype("float32")


with rasterio.open(output_file, "w", **profile) as dst:
    dst.write(score_output, 1)


print("Traversability map saved as:", output_file)


# Display
plt.figure(figsize=(10, 8))

plt.imshow(
    score,
    vmin=0,
    vmax=100
)

plt.colorbar(label="Traversability Score")

plt.title("Jezero Crater Marswalk Traversability")

plt.xlabel("Pixel")
plt.ylabel("Pixel")

plt.show()