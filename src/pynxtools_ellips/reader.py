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
"""MultiFormatReader-based reader for ellipsometry data."""

from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Any, ClassVar, cast

from pynxtools.dataconverter.helpers import extract_atom_types
from pynxtools.dataconverter.readers.multi.reader import MultiFormatReader
from pynxtools.dataconverter.readers.parsers.file_parser import FileParser
from pynxtools.dataconverter.readers.parsers.parsed_data import ParsedData

from pynxtools_ellips.parsers.woollam import WoollamData, WoollamParser


class EllipsometryReader(MultiFormatReader):
    """Reads ellipsometry exports (for now: J.A. Woollam VASE/CompleteEASE)
    and an ELN file into a NeXus template.
    """

    supported_nxdls = ["NXellipsometry"]

    # pynxtools finds the parser for each data file.
    file_parsers: ClassVar[list[type[FileParser]]] = [WoollamParser]
    # The config file for the files of each parser. A config file of the
    # user (-c or a .json input file) wins over it.
    parser_configs: ClassVar[dict[type[FileParser], Traversable]] = {
        WoollamParser: files("pynxtools_ellips") / "config" / "config_woollam.json",
    }

    # How the keys of the ELN file become NeXus paths.
    CONVERT_DICT = {
        "detector": "detector_TYPE[detector_ccd]",
        "Data": "data_collection",
        "derived_parameters": "derived_parameters",
        "instrument": "INSTRUMENT[instrument]",
        "sample": "SAMPLE[sample]",
        "sample_stage": "sample_stage",
        "user": "USER[user]",
        "instrument/angle_of_incidence": "INSTRUMENT[instrument]/angle_of_incidence",
        "instrument/angle_of_incidence/unit": "INSTRUMENT[instrument]/angle_of_incidence/@units",
        "data_software": "data_software/program",
        "experiment_identifier/identifier": "IDENTIFIER[experiment_identifier]/IDENTIFIER[identifier]",
        "experiment_identifier/is_persistent": "IDENTIFIER[experiment_identifier]/IS_PERSISTENT[is_persistent]",
        "software_RC2": "software_TYPE[software_RC2]/program",
        "software_RC2/@url": "software_TYPE[software_RC2]/program/@url",
        "software_RC2/@version": "software_TYPE[software_RC2]/program/@version",
        "instrument_calibration_RC2": "instrument_calibration_DEVICE[instrument_calibration_RC2]",
        "instrument_calibration_RC2/calibration_status": "instrument_calibration_DEVICE[instrument_calibration_RC2]/calibration_status",
        "environment": "ENVIRONMENT[environment_sample]",
        "notes": "NOTE[notes]",
        "light_source": "source_TYPE[source_light]",
        "source_type": "type",
        "rotating_element/unit": "rotating_element/revolutions/@units",
        "beam_source": "beam_TYPE[beam_source]",
    }
    REPLACE_NESTED = {
        "Inc_Det_Angles": "INSTRUMENT[instrument]",
        "Instrument": "INSTRUMENT[instrument]",
    }
    # Keys of the ELN file that say how to read the .dat file. They are
    # options of WoollamParser, not NeXus data.
    ELN_IGNORE_KEYS = [
        "colnames",
        "derived_parameter_type",
        "err-var",
        "filename",
        "parameters",
        "plot_name",
        "sep",
        "skip",
        "spectrum_type",
        "spectrum_unit",
    ]

    def __init__(self, *args, **kwargs):
        """Set up which files the reader reads itself, and in which order."""
        super().__init__(*args, **kwargs)
        # The ELN file can give the layout of the .dat file, so read it first.
        self.processing_order = [".yaml", ".yml"]
        self.extensions = {
            ".yaml": self.handle_eln_file,
            ".yml": self.handle_eln_file,
            ".json": self.set_config_file,
        }

    def handle_eln_file(self, file_path: str) -> dict[str, Any]:
        """
        Read an ELN file as pynxtools does, and take parser options from it.

        The ELN file can also say how the .dat file is laid out, e.g. its
        column names (colnames) and the number of header lines (skip). These
        become options of WoollamParser, so the ELN files of older versions
        of this plugin and of NOMAD keep working. An option given with
        --parser-option wins over the ELN file.
        """
        result = super().handle_eln_file(file_path)
        options = WoollamParser.options_from_eln(self.eln_raw[file_path])
        for name, value in options.items():
            self.parser_options.setdefault(name, value)
        return result

    def combine_entries(self, name: str, entries: list[ParsedData]) -> ParsedData:
        """
        Stop with a clear error if more than one .dat file is given.

        Each .dat file gives the entry "entry", and the reader writes one
        entry per conversion.
        """
        files = ", ".join(str(entry.source) for entry in entries)
        raise ValueError(
            f"The ellips reader converts one .dat file at a time, but got {files}. "
            "Please convert these files separately."
        )

    def get_data_dims(self, key: str, path: str) -> list[str]:
        """
        Return the names for "*" in the config file: the measured signals.

        Example: "DATA[*]" becomes "DATA[Psi_50deg]", "DATA[Delta_50deg]"
        and so on. The search of pynxtools would use all data keys, e.g.
        also measured_data, so this reader gives the signals itself.
        """
        entry = self.current_parsed_entry()
        return list(entry.signals) if isinstance(entry, WoollamData) else []

    def post_process(self) -> dict[str, Any]:
        """
        Add the values that depend on what was read: the spectrum, the
        default plot and the atom types.

        Raises:
            ValueError: If no .dat file was read.
        """
        if not self.parsed:
            raise ValueError(
                "No readable Woollam .dat file was given. The ellips reader "
                "needs one measurement file."
            )
        # WoollamParser makes one entry, named "entry".
        entry = cast(WoollamData, self.parsed["entry"])

        # If the ELN file has a chemical formula, the atom types come from
        # it. The config file uses them if the ELN file gives no atom types.
        formula = self.get_eln_data("/ENTRY[entry]/SAMPLE[sample]/chemical_formula", "")
        if formula:
            entry.metadata["atom_types"] = extract_atom_types(formula)

        spectrum = f"{entry.spectrum_type}_spectrum"
        data = "/ENTRY/data_collection"
        return {
            f"{data}/NAME_spectrum[{spectrum}]": entry.data[spectrum],
            f"{data}/NAME_spectrum[{spectrum}]/@units": entry.spectrum_unit,
            f"{data}/AXISNAME[{entry.spectrum_type}]": {
                "link": f"/entry/data_collection/{spectrum}"
            },
            "/ENTRY/@default": "data_collection",
            f"{data}/@signal": entry.signals[0],
            f"{data}/@axes": entry.spectrum_type,
            f"{data}/title": entry.plot_name,
            f"{data}/@auxiliary_signals": entry.signals[1:],
        }


READER = EllipsometryReader
