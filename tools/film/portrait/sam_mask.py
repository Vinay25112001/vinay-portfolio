"""Soft mask of the sitter with SAM 2.1 from the model catalog, for photos with a busy background (the
row-scan mask in mask_bpy.py needs a plain wall). CPU only: one picture takes well under a minute.

    CUDA_VISIBLE_DEVICES= python sam_mask.py photo.png mask.png x0 y0 x1 y1 [x0 y0 x1 y1 ...]

Each x0..y1 is a box in the photo's pixels: the sitter, then anything held that belongs in the picture (a
tablet, a book), which SAM leaves out of the person; the mask is the union. Needs torch + transformers
with Sam2Model (any local env that has them); the weights come from $FLEET_MODELS/sam2.1-hiera-large.
"""
import os
import sys

import numpy as np
import torch
from PIL import Image
from transformers import Sam2Model, Sam2Processor

src, dst = sys.argv[1], sys.argv[2]
vals = [float(v) for v in sys.argv[3:]]
assert vals and len(vals) % 4 == 0, 'boxes come in fours: x0 y0 x1 y1'
boxes = [vals[i:i + 4] for i in range(0, len(vals), 4)]
path = os.path.join(os.environ['FLEET_MODELS'], 'sam2.1-hiera-large')
torch.set_grad_enabled(False)
proc = Sam2Processor.from_pretrained(path)
model = Sam2Model.from_pretrained(path).to('cpu').eval()
img = Image.open(src).convert('RGB')
inputs = proc(images=img, input_boxes=[boxes], return_tensors='pt')
out = model(**inputs, multimask_output=True)
masks = proc.post_process_masks(out.pred_masks.cpu(), inputs['original_sizes'], binarize=False)[0]
prob = None
for b in range(len(boxes)):
    scores = out.iou_scores[0, b]
    k = int(scores.argmax())
    p = torch.sigmoid(masks[b, k]).numpy()
    prob = p if prob is None else np.maximum(prob, p)
    print('box', b, 'masks scored', [round(float(s), 3) for s in scores], 'kept', k, 'cover %.3f' % float((p > 0.5).mean()))
Image.fromarray(np.clip(prob * 255 + 0.5, 0, 255).astype(np.uint8)).save(dst)
