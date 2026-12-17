# Third-party code and models

## PeakCut
https://github.com/haziqahmedqasmi/PeakCut — MIT licence.

- `splitscreen.py` is adapted from PeakCut's `studio/split.py` (podcast split screen).
- `ai.py` follows PeakCut's approach in `studio/brain.py` and `studio/ai.py` (transcript windows, scored moments
  snapped to sentence ends, tolerant reading of the model's JSON); the code and prompts are ClipStudio's own.
- `campaigns.py` reads the Content Rewards page the way PeakCut's `studio/campaigns.py` does.

ClipStudio is not affiliated with PeakCut.

```
MIT License

Copyright (c) 2026 PeakCut contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## YuNet face detector
`models/face_detection_yunet_2023mar.onnx` — from the OpenCV Zoo (https://github.com/opencv/opencv_zoo),
MIT licence, see `models/LICENSE-yunet.txt`.
