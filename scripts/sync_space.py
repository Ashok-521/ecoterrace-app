"""Copy the shared code and the trained model into hf_space/ before uploading it.
Run from the project folder:  python scripts/sync_space.py
"""
import shutil, os
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for src, dst in [('disease_infer.py', 'disease_infer.py'),
                 ('models/plant_disease_model.h5', 'plant_disease_model.h5'),
                 ('models/disease_classes.json', 'disease_classes.json')]:
    shutil.copy2(os.path.join(root, src), os.path.join(root, 'hf_space', dst))
    print('copied', src)
