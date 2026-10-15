from ultralytics import YOLO
import time

model = YOLO("yolo26s.pt")

source = "Z:/SentinelVision/datasets/MOT20/train/MOT20-01/img1"

debut = time.time()
results = model.predict(source,classes=[0,2], stream=True, save=True)
results = model.track(source, tracker="bytetrack.yaml", classes=[0, 2], save=True)
duree= time.time() - debut
print(f"la duree est de : {duree}")

for r in results:
    print(r.speed)