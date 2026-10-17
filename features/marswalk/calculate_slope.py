import rasterio
import numpy as np
import matplotlib.pyplot as plt

dem_file = "M20_JezeroCrater_CTXDEM_20m.tif"
slope_file = "slope_jezero.tif"

# Open DEM
with rasterio.open(dem_file) as src:

    elevation = src.read(1).astype(float)

    # Save metadata for output
    profile = src.profile.copy()

    pixel_size_x = src.res[0]
    pixel_size_y = src.res[1]

    nodata = src.nodata

    print("DEM shape:", elevation.shape)
    print("NoData:", nodata)

    # Replace NoData with NaN
    if nodata is not None:
        elevation[elevation == nodata] = np.nan

    # Calculate slope
    dz_dy, dz_dx = np.gradient(
        elevation,
        pixel_size_y,
        pixel_size_x
    )

    slope = np.degrees(
        np.arctan(
            np.sqrt(dz_dx**2 + dz_dy**2)
        )
    )

    # Print statistics
    valid_slope = slope[~np.isnan(slope)]

    print("Minimum slope:", np.min(valid_slope))
    print("Maximum slope:", np.max(valid_slope))
    print("Average slope:", np.mean(valid_slope))

    # Prepare GeoTIFF metadata
    profile.update(
        dtype="float32",
        count=1,
        nodata=-9999,
        compress="lzw"
    )

    # Replace NaN with NoData
    slope_output = np.where(
        np.isnan(slope),
        -9999,
        slope
    ).astype("float32")

    # Save slope GeoTIFF
    with rasterio.open(slope_file, "w", **profile) as dst:
        dst.write(slope_output, 1)

print("Slope GeoTIFF saved as:", slope_file)

# Display slope
plt.figure(figsize=(10, 8))

plt.imshow(
    slope,
    cmap="terrain",
    vmin=0,
    vmax=30
)

plt.colorbar(label="Slope (degrees)")
plt.title("Jezero Crater Slope Map")

plt.xlabel("Pixel")
plt.ylabel("Pixel")

plt.show()