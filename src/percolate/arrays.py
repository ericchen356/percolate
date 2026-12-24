"""An array that grows, for the indexes of both paths."""

import numpy as np
from numpy.typing import NDArray


class Growing:
    """An array with room to spare, so that adding a row does not copy all others."""

    def __init__(self, empty: NDArray) -> None:
        self._data = empty
        self._size = 0

    @property
    def used(self) -> NDArray:
        return self._data[: self._size]

    def extend(self, rows: NDArray) -> None:
        size = self._size + len(rows)
        if size > len(self._data):
            shape = (max(size, 2 * len(self._data)), *self._data.shape[1:])
            bigger = np.empty(shape, dtype=self._data.dtype)
            bigger[: self._size] = self.used
            self._data = bigger
        self._data[self._size : size] = rows
        self._size = size
