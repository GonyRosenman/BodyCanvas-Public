"""Image encoding with Python file I/O for Unicode and Windows/WSL UNC paths."""
from pathlib import Path


def write_image(path, image, parameters=()):
    import cv2
    path=Path(path)
    ok, encoded=cv2.imencode(path.suffix, image, list(parameters))
    if not ok:raise OSError('Could not encode proof image: '+str(path))
    data=encoded.tobytes()
    with path.open('xb')as stream:
        if stream.write(data)!=len(data):raise OSError('Short proof image write: '+str(path))
