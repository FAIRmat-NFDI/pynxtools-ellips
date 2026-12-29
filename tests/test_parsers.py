# SPDX-FileCopyrightText: The pynxtools-ellips Authors
#
# This file is part of pynxtools-ellips.
#
# SPDX-License-Identifier: Apache-2.0
"""Tests for WoollamParser and how the reader uses it."""

import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml
from pynxtools.dataconverter.readers.parsers.probe import FileProbe
from pynxtools.dataconverter.readers.parsers.registry import UnsupportedFileError

from pynxtools_ellips.parsers.woollam import WoollamData, WoollamParser
from pynxtools_ellips.reader import EllipsometryReader

DATA = Path(__file__).parent / "data"
DAT_FILE = DATA / "test-data.dat"
ELN_FILE = DATA / "eln_data.yaml"


def read_eln(path: Path = ELN_FILE) -> dict:
    """Read an ELN file and return its content as a dict."""
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)


def parse(**options) -> WoollamData:
    """
    Read the example .dat file with WoollamParser and return its entry.

    The options are the layout options of the parser, e.g. ``skip=3``.
    Options that are not given get their default value.
    """
    parser = WoollamParser()
    parser.parse(FileProbe.from_path(DAT_FILE), **options)
    entry = parser.data["entry"]
    assert isinstance(entry, WoollamData)
    return entry


def convert(*paths: Path, **kwargs) -> dict:
    """
    Convert the files with the ellips reader and return the filled template.

    Extra keywords are passed on to the reader, e.g.
    ``parser_options={"plot_name": "My plot"}`` or ``skip_unsupported=True``.
    """
    reader = EllipsometryReader()
    return reader.read(template={}, file_paths=tuple(map(str, paths)), **kwargs)


# Which files WoollamParser reads


def test_reads_woollam_export():
    """WoollamParser accepts the example Woollam export."""
    assert WoollamParser.match(FileProbe.from_path(DAT_FILE))


@pytest.mark.parametrize(
    "name, content, reason",
    [
        pytest.param(
            "other.dat", "1\t2\t3\n4\t5\t6\n", "expected format", id="other-dat"
        ),
        pytest.param(
            "data.txt", DAT_FILE.read_text(), "extension", id="wrong-extension"
        ),
        pytest.param("binary.dat", "VASEmethod[\x00", "expected format", id="binary"),
    ],
)
def test_rejects_other_files(tmp_path, name, content, reason):
    """
    WoollamParser turns down files that are not Woollam exports, and says why.

    Examples: a .dat file without "VASEmethod[" in its first lines, a Woollam
    export saved as .txt, and a file with a NUL byte (a binary file).
    """
    path = tmp_path / name
    path.write_text(content)
    result = WoollamParser.match(FileProbe.from_path(path))
    assert not result
    assert reason in result.reason


# What WoollamParser reads


def test_reads_signals_and_links():
    """
    The parser finds one signal per measured value and angle, e.g. Psi_50deg.

    Each signal is a link to its slice of measured_data, and its errors are a
    link to the same slice of measured_data_errors. Only the first signal
    gets a long name.
    """
    entry = parse()
    assert entry.signals == [
        f"{name}_{angle}deg" for name in ("Psi", "Delta") for angle in (50, 60, 70)
    ]
    assert entry.data["measured_data"].shape == (3, 2, 1088)
    assert entry.data["wavelength_spectrum"].shape == (1088,)
    assert entry.get_data("Delta_60deg") == {
        "link": "/entry/data_collection/measured_data",
        "shape": np.index_exp[1, 1, :],
    }
    assert entry.get_data("Psi_50deg_errors")["link"] == (
        "/entry/data_collection/measured_data_errors"
    )
    assert entry.metadata == {"Psi_50deg_long_name": "Psi and Delta (degree)"}


def test_options_from_eln_equal_the_defaults():
    """
    The layout in the example ELN file is the same as the default options.

    So the example .dat file gives the same signals with and without the ELN
    file.
    """
    options = WoollamParser.options_from_eln(read_eln())
    assert options == WoollamParser.check_options({})
    assert parse(**options).signals == parse().signals


def test_options_from_eln_take_only_parser_options():
    """
    Only the parser options are taken from an ELN file.

    Here, "skip" is a top-level key and "spectrum_type" is in the "Data"
    section. "title" is NeXus data, not a parser option, so it is left out.
    """
    eln = {"skip": 5, "title": "A title", "Data": {"spectrum_type": "energy"}}
    assert WoollamParser.options_from_eln(eln) == {
        "skip": 5,
        "spectrum_type": "energy",
    }


def test_unknown_spectrum_type_fails():
    """A spectrum type that is not one of the column names gives an error."""
    with pytest.raises(ValueError, match="spectrum type 'energy' not found"):
        parse(spectrum_type="energy")


# How the reader uses WoollamParser


def test_dat_file_without_eln_file():
    """
    A .dat file can be converted without an ELN file.

    The default options are used for its layout. The NeXus file then has the
    data, but no ELN values such as the sample name.
    """
    template = convert(DAT_FILE)
    assert template["/ENTRY[entry]/data_collection/@signal"] == "Psi_50deg"
    assert template["/ENTRY[entry]/SAMPLE[sample]/name"] is None


def test_parser_option_wins_over_eln_file():
    """
    A parser option given by the user wins over the same key in the ELN file.

    The ELN file says "Psi and Delta" for plot_name, the user says "My plot".
    """
    template = convert(ELN_FILE, DAT_FILE, parser_options={"plot_name": "My plot"})
    assert template["/ENTRY[entry]/data_collection/title"] == "My plot"


def test_atom_types_from_chemical_formula(tmp_path):
    """
    If the ELN file has a chemical formula but no atom types, the atom types
    come from the formula: "SiO2" gives ["O", "Si"].
    """
    eln = read_eln()
    del eln["sample"]["atom_types"]
    eln_file = tmp_path / "eln_data.yaml"
    eln_file.write_text(yaml.safe_dump(eln))
    template = convert(eln_file, DAT_FILE)
    assert template["/ENTRY[entry]/SAMPLE[sample]/atom_types"] == ["O", "Si"]


def test_two_dat_files_fail(tmp_path):
    """Two .dat files in one conversion give a clear error."""
    other = tmp_path / "other.dat"
    shutil.copy(DAT_FILE, other)
    with pytest.raises(ValueError, match="one .dat file at a time"):
        convert(ELN_FILE, DAT_FILE, other)


@pytest.mark.parametrize("skip_unsupported", [False, True])
def test_other_dat_file(tmp_path, skip_unsupported):
    """
    A .dat file that is not a Woollam export stops the conversion with an
    error. With skip_unsupported, it is skipped and the Woollam file is
    still converted.
    """
    other = tmp_path / "other.dat"
    other.write_text("1\t2\t3\n")
    if not skip_unsupported:
        with pytest.raises(UnsupportedFileError, match="other.dat"):
            convert(ELN_FILE, other, DAT_FILE)
        return
    template = convert(ELN_FILE, other, DAT_FILE, skip_unsupported=True)
    assert template["/ENTRY[entry]/data_collection/@signal"] == "Psi_50deg"
