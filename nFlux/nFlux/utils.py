import numpy as np
from multiprocessing.shared_memory import SharedMemory
from multiprocessing import Manager
from random import choices
from string import ascii_lowercase
from joblib import Parallel, delayed, cpu_count
from psutil import cpu_percent
from functools import partial
from inspect import getfullargspec
from typing import List
from itertools import product, zip_longest
from datetime import datetime, timedelta
from tqdm.auto import tqdm
import os
import optuna
optuna.logging.set_verbosity(optuna.logging.ERROR)


def iterable(obj) -> bool:
    """Returns True if object is iterable (but not string)"""
    if isinstance(obj, str) or isinstance(obj, tuple):
        return False

    try:
        iter(obj)
        return True
    except:
        return False
        
        
def shmExists(name):
    """Check if shared memory region exists"""
    try:
        shm = SharedMemory(name=name, create=False)
        shm.close()
        return True
    except FileNotFoundError:
        return False


def flatList(list_of_lists: List[List]) -> List:
    """Creates flat list with all items from list of lists"""
    return [item for sublist in list_of_lists for item in sublist]


class tqdmParallel(Parallel):
    """Shows progress bar when parallel processing, can be used instead of joblib.Parallel class"""

    def __init__(self, progress=True, total=None, postfix=None, n_jobs=cpu_count()//2, **kwargs):
        self.progress = progress
        self.total = total
        self.lasttime = datetime.now()
        self.postfix = postfix if type(postfix) is dict else {'name': postfix} if postfix is not None else None
        super().__init__(n_jobs=n_jobs, **kwargs)

    def __call__(self, *args, **kwargs):
        with tqdm(disable=not self.progress, total=self.total) as self._pbar:
            return Parallel.__call__(self, *args, **kwargs)

    def print_progress(self):
        if self.total is None:
            self._pbar.total = self.n_dispatched_tasks
        self._pbar.n = self.n_completed_tasks

        if datetime.now() > self.lasttime + timedelta(milliseconds=500):
            postfix = {'cpu': f'{cpu_percent():1.0f}%'}

            # add user specified postfix values to the progress bar
            if self.postfix is not None:
                # evaluate postfix values if callables was specified
                if isinstance(self.postfix, dict):
                    user_postfix = {key: value() if callable(value) else value for key, value in self.postfix.items()}
                else:
                    user_postfix = {'value': self.postfix() if callable(self.postfix) else self.postfix}
                postfix = {**postfix, **user_postfix}  # merge dict operator with python 3.8 compatibility

            self._pbar.set_postfix(postfix, refresh=True)
            self.lasttime = datetime.now()


def plist(*args) -> List:
    """Creates product parameter list from a bunch of iterables/values"""
    return list(product(*(p if iterable(p) else [p] for p in args)))


def tpl(x):
    """Convert value/dict to tuple"""
    return x if isinstance(x, tuple) else tuple(x.values()) if isinstance(x, dict) else (x,)


def pmap(func: callable, *args, params: List[tuple] = None, combine: bool = False, **kwargs):
    """
    Parallel map/starmap implementation via tqdmParallel

    Parameters
    ----------
    func : callable
        Function to apply to each parameter combination
    *args
        Positional arguments to be passed to the func
    params : List[tuple], optional
        List of parameter combinations, by default None
    combine : bool, optional
        If True, combine parameter list with results, by default False
    **kwargs
        Additional arguments to be passed to the tqdmParallel:
        desc : str, optional
            Progress bar description, by default empty
        n_jobs : int
            Parallel jobs count, by default half of the available cores
        progress : bool
            True to show progress bar, enabled by default
    """
    param_list = params if params is not None else plist(*args)
    with tqdmParallel(total=len(param_list), **kwargs) as P:
        FUNC = delayed(func)
        result = P(FUNC(*tpl(param)) for param in param_list)

    # combine parameter list with results if specified
    return [(*p, *tpl(v)) for p, v in zip(param_list, result)] if combine else result


def common_type(types: list|set) -> type:
    """
    Find the common type among the given types.
    Args:
        types (list): A list of types.
    Returns:
        type: The common type among the given types.
    """
    if all(issubclass(t, int) for t in types):
        return int
    elif any(issubclass(t, str) for t in types):
        return np.dtype('U32')
    elif any(issubclass(t, float) for t in types):
        return float
    else:
        return object


class Opt:
    def __init__(self, target):
        self.target = target.__wrapped__ if hasattr(target, '__wrapped__') else target
        spec = getfullargspec(self.target)
        self.args = spec.args
        self.log_columns = self.args
        self.annotations = spec.annotations
        defaults = [] if spec.defaults is None else reversed(spec.defaults)
        self.defaults = dict(reversed(list(zip_longest(reversed(self.args), defaults, fillvalue=100))))
        self.log = []


def _suggest(trial, key, value):
    """create trial.suggest_XXX object for specified value"""

    if type(value) is list:
        return trial.suggest_categorical(key, value)
    elif type(value) is tuple and len(value) >= 2:
        if isinstance(value[0], int) and isinstance(value[1], int):
            return trial.suggest_int(key, value[0], value[1])
        else:
            return trial.suggest_float(key, value[0], value[1])


class TOptuna(Opt):
    """Optuna-based bayesian optimization class"""

    def __init__(self, target, storage_url=None, study_name=None, what=None, direction='maximize'):
        super().__init__(target)
        self.log = Manager().list()
        self.what = what
        if storage_url is None:
            uniq = ''.join(choices(ascii_lowercase, k=8))
            self.temp_dbname = f'~optuna_{uniq}.db'
            storage_url = f'sqlite:///{self.temp_dbname}'
        else:
            self.temp_dbname = None

        self.study = optuna.create_study(
            study_name=study_name,
            storage=storage_url,
            load_if_exists=True,
            direction=direction
        )

    def objective(self, trial):
        """run one trial with optuna-sampled parameter values"""
        params = {key: _suggest(trial, key, value) for key, value in self.defaults.items()}
        value = self.target(**params)
        self.log.append((*params.values(), value))

        if type(value) is dict:
            if self.what is None:
                result = value[list(value.keys())[0]]   # use the first dict value as fitness
            else:
                result = value[self.what]   # use the 'what' field value
        elif type(value) is list or type(value) is tuple:
            if self.what is None:
                result = value[0]
            else:
                result = value[self.what]
        else:
            result = value

        return result

    def bestValue(self):
        return self.study.best_value

    def run(self, attempts=128, n_jobs=-1, n_trials=1, backend='multiprocessing', postfix={}):
        """parallel optuna-based bayesian optimization"""
        # TODO: postfix don't work correctly
        pmap(
            partial(self.study.optimize, n_trials=n_trials),
            [self.objective] * attempts,
            postfix=postfix | {self.what: self.bestValue} if self.what is not None else {'value': self.bestValue},
            n_jobs=n_jobs,
            backend=backend
        )
        
        # Clean up temporary database file if used
        try:
            os.remove(self.temp_dbname)
        except OSError:
            pass  # Ignore if file can't be removed because it wasn't specified (user wants to use existing database)
        
        return self.study.best_params


def optrun(target, what=None, direction='maximize', postfix={}, **kwargs):
    """single-line func wrapper for TOptuna"""
    G = TOptuna(target, what=what, direction=direction)
    G.run(postfix=postfix, **kwargs)

    # expand dicts from the log to values if necessary
    value = G.log[0][-1]
    if isinstance(value, dict):
        result_list = [(*p[:-1], *p[-1].values()) for p in G.log]
        columns = G.args + list(value.keys())
    else:
        result_list = G.log[:]
        columns = G.args + ['value']

    # create structured array for result
    dtype = [(col, common_type({type(r[i]) for r in result_list})) for i, col in enumerate(columns)]
    return np.array(result_list, dtype=dtype).view(np.recarray)

