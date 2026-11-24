# EcoScan – Occlusion-Aware Multi-Object Waste Detection

EcoScan detects and classifies multiple waste items in a single image into five material classes: **cardboard, glass, metal, paper and plastic**. It focuses on a common real-world problem: when waste items overlap or lie inside one another, lightweight detectors often miss the partly hidden ones.

The project has two parts:

1. **Research:** a study of why a lightweight YOLO11n detector fails on crowded waste images, and a training-level modification, **OA-Aux** (Occlusion-Aware Auxiliary head), that gives a modest improvement on crowded scenes without increasing model size or inference time.
2. **Application:** a web app (React + Node.js + Flask) that runs the trained model on uploaded images and shows the detected items, their classes and confidence scores, scan history and a PDF report.

> Major Project, Group G14 · Department of Computer Science & Engineering, Guru Nanak Dev Engineering College, Ludhiana

---

## The problem

| Test images | mAP50 (baseline YOLO11n) |
|---|---|
| Single item per image | 0.94 |
| Crowded (2+ overlapping items) | 0.63 |

An object-level analysis of all 597 objects in the crowded test images showed that the largest group of errors (41.5%) came from a **partly hidden item being merged into the box of the item next to it**. Non-maximum suppression removed no correct detection, so the problem lies in what the network learns during training, not in post-processing.

## The method: OA-Aux

OA-Aux adds a second detection head that is used **only during training** and removed afterwards.

- **Auxiliary head** on the neck outputs (P3, P4, P5), sharing the backbone and neck with the main head.
- **Relaxed label assignment:** the auxiliary head uses the top 20 candidate points per object instead of 10, giving hidden objects more training samples.
- **Occlusion weight:** each object's training target is weighted by how much it is covered by its neighbour:
  `w = 0.5 + 0.5 × min(1, coverage / 0.5)`. Fully visible items get 0.5, items half or more hidden get 1.0.
- **Loss:** `L = L_main + 0.25 × L_aux`.
- **Removed after training:** the deployed model has the same 2,598,023 parameters and 6.4 GFLOPs as YOLO11n.

## Results

All models: YOLO11n, 150 epochs, identical settings, NVIDIA Tesla T4.

| Model | Crowded mAP50 | Crowded mAP50-95 | Test mAP50 | Val mAP50-95 |
|---|---|---|---|---|
| YOLO11n baseline | 0.630 | 0.471 | 0.693 | 0.448 |
| + EMA attention | 0.625 | 0.451 | 0.684 | – |
| + Centre-guided branch | 0.607 | 0.441 | 0.680 | – |
| **+ OA-Aux (proposed)** | **0.643** | **0.477** | **0.703** | **0.457** |

Ablation (crowded mAP50 / val mAP50-95):

| # | Aux head | Top-k 20 | Occlusion weight | Crowded mAP50 | Val mAP50-95 |
|---|---|---|---|---|---|
| 1 | – | – | – | 0.630 | 0.448 |
| 2 | ✓ | – | – | 0.616 | 0.444 |
| 3 | ✓ | – | ✓ | 0.624 | 0.447 |
| 4 | ✓ | ✓ | – | 0.642 | 0.433 |
| 5 | ✓ | ✓ | ✓ | **0.643** | **0.457** |

The gains are modest and come from single training runs; the baseline varied by about ±0.007 crowded mAP50 across three runs.

## Dataset

- 2,325 images, 8,140 labelled objects, 5 classes
- About 600 images collected by the team; the rest from public waste datasets (including MultiTrash, Ocean Dirt and Waste Material Detection), relabelled to the same class rules
- Annotated in Roboflow (mostly polygons, converted to boxes for training)
- Split: 1,676 train / 410 validation / 239 test; test split further into 120 single-item and 119 crowded images
- Stored at 512 × 512, trained at 640 × 640

## Web application

- Upload an image and run detection
- Annotated image with a box and label for each item
- Detections grouped by material, with per-object confidence
- Scan history per user
- PDF report of each scan

**Architecture:** React frontend → Node.js / Express backend (auth, uploads, MongoDB history) → Flask AI server (loads the OA-Aux model and runs detection).

## Tech stack

| Part | Tools |
|---|---|
| Model | Python, PyTorch, Ultralytics 8.4.208 (YOLO11n), OpenCV |
| Data | Roboflow |
| Frontend | React, TypeScript, Vite, Tailwind CSS |
| Backend | Node.js, Express.js, MongoDB |
| Model server | Flask |
| Training | Google Colab / Kaggle (Tesla T4) |

## Project structure

```
EcoScan/
├── waste-ai-frontend/      # React + TypeScript web app
├── waste-ai-backend/       # Node.js/Express API and Flask AI server
│   ├── ai_server.py        # Flask server that loads the OA-Aux model
│   ├── best_inference.pt   # trained OA-Aux model (auxiliary head removed)
│   └── requirements.txt
├── .gitignore
└── README.md
```

## Running locally

```bash
git clone https://github.com/taranvir05/EcoScan.git
cd EcoScan
```

**Frontend**
```bash
cd waste-ai-frontend
npm install
npm run dev
```

**Backend (Node.js)**
```bash
cd waste-ai-backend
npm install
npm run dev
```
Create a `.env` file with your own MongoDB connection string and JWT secret. Do not commit it.

**AI server (Python)**
```bash
cd waste-ai-backend
pip install -r requirements.txt
python ai_server.py
```
On start-up the log should show `Model parameters: 2598023`.

> Note: the model file contains a training-only layer called `AuxTap`. `ai_server.py` registers a small placeholder class for it before loading, so no training code is needed to run the model.

## Limitations and future work

- Improvements are modest and based on single training runs; repeating OA-Aux training would give a mean and spread.
- Paper and heavily hidden items remain the hardest cases.
- Future work: more real-world cluttered images, using polygon masks to measure true visible area, online deployment of the full app, and integration with sorting hardware.

## Author

Taranvir Kaur 