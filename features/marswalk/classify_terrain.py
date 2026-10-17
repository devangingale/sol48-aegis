import rasterio
import numpy as np
import matplotlib.pyplot as plt

# Open slope map
with rasterio.open("slope.tif") as src:
    slope = src.read(1)

# Create traversability score
score = np.full(slope.shape, np.nan)

score[(slope >= 0) & (slope < 5)] = 100
score[(slope >= 5) & (slope < 15)] = 70
score[(slope >= 15) & (slope < 20)] = 30
score[slope >= 20] = 0

# Display
plt.figure(figsize=(10, 8))

plt.imshow(score, cmap="RdYlGn", vmin=0, vmax=100)

plt.colorbar(label="Traversability Score")

plt.title("Jezero Crater Marswalk Traversability")

plt.xlabel("Pixel")
plt.ylabel("Pixel")

plt.show()