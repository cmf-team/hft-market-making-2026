import os
from setuptools import setup, Extension, find_packages
import numpy as np

extra_compile_args = [
    "-g0", 
    "-DNPY_NO_DEPRECATED_API=NPY_1_7_API_VERSION",
    "-fvisibility=hidden",
    "-ffunction-sections", "-fdata-sections",
    "-Os"
]
extra_link_args = ["-Wl,--strip-all"]

simulator_module = Extension('nFlux.simulator',
    sources=['nFlux/simulator.pyx'],
    include_dirs=[np.get_include()],
    language='c++',
    extra_compile_args=extra_compile_args,
    extra_link_args=extra_link_args
)

__location__ = os.path.realpath(os.path.join(os.getcwd(), os.path.dirname(__file__)))

setup(
    name='nFlux',
    description='nFlux is a framework that implements pipelined approach to trading',
    version='0.4',
    long_description_content_type='text/markdown',
    packages=find_packages(),
    classifiers=[
        'Programming Language :: Python',
        'Programming Language :: Python :: 3.9',
        'Programming Language :: Python :: 3.10',
        'Programming Language :: Python :: 3.11',
        'Programming Language :: Python :: 3.12',
        'Operating System :: OS Independent',
    ],
    python_requires='>=3.9',
    ext_modules=[simulator_module]
)
