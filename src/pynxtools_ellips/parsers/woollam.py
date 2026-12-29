#
# Copyright The NOMAD Authors.
#
# This file is part of NOMAD. See https://nomad-lab.eu for further info.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Parses J.A. Woollam VASE/CompleteEASE tabular ellipsometry exports."""

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from pynxtools.dataconverter.readers.parsers.file_parser import FileParser
from pynxtools.dataconverter.readers.parsers.parsed_data import ParsedData
from pynxtools.dataconverter.readers.parsers.probe import FileProbe

__all__ = ["WoollamData", "WoollamOptions", "WoollamParser"]

# The columns of a Psi/Delta export, from left to right.
PSI_DELTA_COLUMNS = [
    "type",
    "wavelength",
    "angle_of_incidence",
    "Psi",
    "Delta",
    "err.Psi",
    "err.Delta",
]


@dataclass
class WoollamOptions:
    """
    How a Woollam .dat file is laid out.

    The file has no line with column names, so the layout cannot be read
    from the file itself. The defaults fit a Psi/Delta export of
    CompleteEASE, like the example file of this plugin. For other exports,
    give the options in the ELN file (as before) or with --parser-option.
    """

    # The names of the columns, from left to right.
    colnames: list[str] = field(default_factory=lambda: list(PSI_DELTA_COLUMNS))
    # The character between two columns. "\t" is a tab.
    sep: str = "\\t"
    # The number of header lines before the data.
    skip: int = 3
    # What was measured: "Psi/Delta", "tan(Psi)/cos(Delta)" or a Mueller matrix.
    data_type: str = "Psi/Delta"
    # The column with the spectrum (x axis), and its unit.
    spectrum_type: str = "wavelength"
    spectrum_unit: str = "angstrom"
    # The name of the values in the last column, e.g. "depolarization".
    derived_parameter_type: str = "depolarization"
    # The title of the plot.
    plot_name: str = "Psi and Delta"


# The options that the ELN file gives in its "Data" section.
DATA_SECTION_OPTIONS = ("data_type", "spectrum_type", "spectrum_unit")


@dataclass
class WoollamData(ParsedData):
    """
    What WoollamParser read from one file.

    Each measured signal (e.g. Psi at 50 degrees, "Psi_50deg") is one slice
    of the array measured_data. The NeXus file stores it as a link to that
    slice, so the numbers are written only once.

    Attributes:
        signals: The names of the signals, e.g. ["Psi_50deg", "Delta_50deg"].
        links: The link for each signal and its errors, by name, e.g.
            "Psi_50deg" and "Psi_50deg_errors".
        spectrum_type: The name of the spectrum, e.g. "wavelength".
        spectrum_unit: The unit of the spectrum, e.g. "angstrom".
        plot_name: The title of the plot.
    """

    signals: list[str] = field(default_factory=list)
    links: dict[str, dict[str, Any]] = field(default_factory=dict)
    spectrum_type: str = ""
    spectrum_unit: str = ""
    plot_name: str = ""

    def get_data(self, path: str) -> Any:
        """Return the link of a signal, or else the array under ``path``."""
        if path in self.links:
            return self.links[path]
        return super().get_data(path)


class WoollamParser(FileParser):
    """
    Reads a J.A. Woollam VASE/CompleteEASE export (e.g. from an RC2
    ellipsometer).

    The file is a table with one column per signal and one row per angle of
    incidence and wavelength. The rows of each angle come one block after
    the other.
    """

    supported_file_extensions = (".dat",)
    supported_vendor = "J.A. Woollam Co."
    options_schema = WoollamOptions

    @classmethod
    def matches_file(cls, probe: FileProbe) -> bool:
        """A Woollam export names its method in the first lines, e.g.
        ``VASEmethod[EllipsometerType=4, ...]``."""
        text = probe.text_head
        if text is None:
            return False
        return "VASEmethod[" in "\n".join(text.splitlines()[:5])

    @classmethod
    def options_from_eln(cls, eln: dict[str, Any]) -> dict[str, Any]:
        """
        Take the options of this parser from an ELN file.

        Most options are top-level keys, e.g. ``colnames`` or ``skip``. The
        options in ``DATA_SECTION_OPTIONS`` are in the ``Data`` section.
        """
        data_section = eln.get("Data") or {}
        options = {}
        for name in cls.option_names():
            source = data_section if name in DATA_SECTION_OPTIONS else eln
            if name in source:
                options[name] = source[name]
        return options

    def _parse(self, probe: FileProbe, **options: Any) -> dict[str, ParsedData]:
        """Read the file into one entry, named "entry"."""
        header = dict(options)
        # "\t" in the ELN file is a backslash and a "t". Make it a tab.
        header["sep"] = header["sep"].encode("utf-8").decode("unicode_escape")
        spectrum_type = header["spectrum_type"]
        if spectrum_type not in header["colnames"]:
            raise ValueError(f"spectrum type '{spectrum_type}' not found in 'colnames'")

        whole_data = _load_as_pandas_array(probe.path, header)
        unique_angles, counts = _data_set_dims(whole_data)
        labels = _header_labels(header, unique_angles)
        measured_data, measured_data_errors = _data_array(
            whole_data, unique_angles, counts, labels
        )

        entry = WoollamData(
            spectrum_type=spectrum_type,
            spectrum_unit=(
                "angstrom"
                if header["spectrum_unit"] == "Angstroms"
                else header["spectrum_unit"]
            ),
            plot_name=header["plot_name"],
        )
        entry.data["measured_data"] = measured_data
        entry.data["measured_data_errors"] = measured_data_errors
        entry.data[header["derived_parameter_type"]] = _parameter_array(
            whole_data, header, unique_angles, counts
        )
        entry.data[f"{spectrum_type}_spectrum"] = (
            whole_data[spectrum_type].to_numpy()[0 : counts[0]].astype("float64")
        )
        entry.data["angle_of_detection"] = unique_angles
        entry.data["angle_of_incidence"] = unique_angles

        # One link per signal and per error, to its slice of the arrays.
        data_list = list(labels.values())
        entry.signals = [key for val in data_list for key in val]
        for dindx, val in enumerate(data_list):
            for index, key in enumerate(val):
                entry.links[key] = {
                    "link": "/entry/data_collection/measured_data",
                    "shape": np.index_exp[index, dindx, :],
                }
                entry.links[f"{key}_errors"] = {
                    "link": "/entry/data_collection/measured_data_errors",
                    "shape": np.index_exp[index, dindx, :],
                }
        # Only the first signal gets a long name, as before.
        if entry.signals:
            entry.metadata[f"{entry.signals[0]}_long_name"] = (
                f"{entry.plot_name} (degree)"
            )
        return {"entry": entry}


def _load_as_pandas_array(my_file, header):
    """
    Read the table of the .dat file into a pandas DataFrame.

    The options in ``header`` say how: ``colnames`` gives the names of the
    columns, ``skip`` the number of header lines to leave out, and ``sep``
    the character between two columns (e.g. a tab).
    """
    return pd.read_csv(
        my_file,
        # use header = None and names to define custom column names
        header=None,
        names=header["colnames"],
        skiprows=header["skip"],
        delimiter=header["sep"],
    )


def _header_labels(header, unique_angles):
    """
    Make the names of the signals, for each measured value and angle.

    Example: for "Psi/Delta" and the angles 50 and 60, this gives
    {"Psi": ["Psi_50deg", "Psi_60deg"], "Delta": ["Delta_50deg", "Delta_60deg"]}.
    For a Mueller matrix, the values are m11 to m44.
    """

    if header["data_type"] == "Psi/Delta":
        labels = {"Psi": [], "Delta": []}
    elif header["data_type"] == "tan(Psi)/cos(Delta)":
        labels = {"tan(Psi)": [], "cos(Delta)": []}
    else:
        labels = {}
        for i in range(1, 5):
            for j in range(1, 5):
                labels.update({f"m{i}{j}": []})

    for angle in enumerate(unique_angles):
        for key, val in labels.items():
            val.append(f"{key}_{int(angle[1])}deg")

    return labels


def _data_set_dims(whole_data):
    """
    Find the angles of incidence, and how many rows each angle has.

    Only the rows of type "E" (the measured values) are counted. Example:
    the angles [50, 60, 70] with 1088 rows each.
    """
    energy = whole_data["type"].astype(str).values.tolist().count("E")
    unique_angles, counts = np.unique(
        whole_data["angle_of_incidence"].to_numpy()[0:energy].astype("int64"),
        return_counts=True,
    )

    return unique_angles, counts


def _parameter_array(whole_data, header, unique_angles, counts):
    """
    Read the derived values (e.g. the depolarization) into one array.

    They are in the last column that has values, in the blocks after the
    measured values. The array has one row per angle:
    (number of angles, 1, number of wavelengths).
    """
    my_data_array = np.empty([len(unique_angles), 1, counts[0]])

    block_idx = [np.int64(0)]
    index = 0
    while index < len(whole_data):
        index += counts[0]
        block_idx.append(index)

    # derived parameters:
    # takes last but one column from the right (skips empty columns):
    data_index = 1
    temp = (
        whole_data[header["colnames"][-data_index]]
        .to_numpy()[block_idx[-1] - 1]
        .astype("float64")
    )

    while math.isnan(temp):
        temp = (
            whole_data[header["colnames"][-data_index]]
            .to_numpy()[block_idx[-1] - 1]
            .astype("float64")
        )
        data_index += 1

    for index in range(len(unique_angles)):
        my_data_array[index, 0, :] = (
            whole_data[header["colnames"][-data_index]]
            .to_numpy()[block_idx[index + 6] : block_idx[index + 7]]
            .astype("float64")
        )

    return my_data_array


def _data_array(whole_data, unique_angles, counts, labels):
    """
    Read the measured values and their errors into two arrays.

    Both arrays have the shape (number of angles, number of measured values,
    number of wavelengths). Example: Psi and Delta at 3 angles and 1088
    wavelengths give (3, 2, 1088). The errors come from the columns that
    start with "err.", e.g. "err.Psi".
    """

    my_data_array = np.empty([len(unique_angles), len(labels), counts[0]])
    my_error_array = np.empty([len(unique_angles), len(labels), counts[0]])

    block_idx = [np.int64(0)]
    index = 0
    while index < len(whole_data):
        index += counts[0]
        block_idx.append(index)

    data_index = 0
    for key, val in labels.items():
        for index in range(len(val)):
            my_data_array[index, data_index, :] = (
                whole_data[key]
                .to_numpy()[block_idx[index] : block_idx[index + 1]]
                .astype("float64")
            )
        data_index += 1

    data_index = 0
    for key, val in labels.items():
        for index in range(len(val)):
            my_error_array[index, data_index, :] = (
                whole_data[f"err.{key}"]
                .to_numpy()[block_idx[index] : block_idx[index + 1]]
                .astype("float64")
            )
        data_index += 1

    return my_data_array, my_error_array
