# Make `python -m unittest discover -s tests -t .` work from the repository root
# without installing the package.
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
