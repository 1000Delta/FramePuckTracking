"""Launch the Puck camera worker with the headset's Controller Utils dependencies."""
import os
from pathlib import Path
import sys

optical = Path(os.environ["FRAME_PUCK_OPTICAL"])
sys.path.insert(0, str(optical))
from frame_camera_runtime import numpy_python

python = numpy_python(optical.parents[1] / "app-data")
os.environ["PYTHONPATH"] = str(optical)
os.execv(python, [str(python), "-Bu", os.environ["FRAME_PUCK_CAMERA_WORKER"], sys.argv[1]])
