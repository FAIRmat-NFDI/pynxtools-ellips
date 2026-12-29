# Reader architecture

`pynxtools-ellips` is a `pynxtools` reader plugin, built on the [`MultiFormatReader`](https://fairmat-nfdi.github.io/pynxtools/how-tos/use-multi-format-reader.html){:target="_blank" rel="noopener"} of `pynxtools`. This page explains how the pieces fit together and where a new vendor format would go.

## How the input files are read

`EllipsometryReader` (`src/pynxtools_ellips/reader.py`) is registered as the `ellips` reader. When you start a conversion, `pynxtools` looks at each input file and chooses the file parser that can read it. The reader has one file parser for now, `WoollamParser`, which reads J.A. Woollam VASE/CompleteEASE exports (`.dat`). It does not rely on the file extension alone: it also checks that the first lines of the file name the acquisition method, for example `VASEmethod[EllipsometerType=4, ...]`. If no parser can read a file, the conversion stops with an error that explains why. Add `--skip-unsupported` to the command to skip such files with a warning instead.

The ELN file (`.yaml`) and a config file of your own (`.json`) are read by `pynxtools` itself. Each conversion reads exactly one `.dat` file, because the reader writes one NeXus entry per conversion.

## The layout of the .dat file

A Woollam export has no line with column names, so the parser cannot find out from the file which column holds what. The layout is given as options of `WoollamParser` instead: the column names (`colnames`), the character between two columns (`sep`), the number of header lines (`skip`), what was measured (`data_type`), the spectrum and its unit (`spectrum_type`, `spectrum_unit`), the name of the derived values (`derived_parameter_type`) and the title of the plot (`plot_name`).

The defaults of these options fit a Psi/Delta export of CompleteEASE, like the example file of this plugin, so such a file can be converted on its own. For other exports, you can give the options in two ways. The ELN file can contain them, as in earlier versions of this plugin: `data_type`, `spectrum_type` and `spectrum_unit` go into its `Data` section, and the others are top-level keys. This is also how the ELN of the NOMAD example passes them. You can also give them on the command line, for example `--parser-option skip=5`. An option on the command line wins over the same option in the ELN file. The reader reads the ELN file before the `.dat` file, so the order of the input files does not matter.

## The config file

`config/config_woollam.json` is the default config file for the files of `WoollamParser`. It maps the measured data with `@data` and the values of the ELN file with `@eln`, so only the ELN values that the config file names end up in the NeXus file. If you give your own config file (`-c` or a `.json` input file), it is used instead.

The repeated fields for each angle and signal, such as `Psi_50deg` or `Delta_60deg`, use the wildcard `*` of the `MultiFormatReader`:

```json
"/ENTRY[entry]/data_collection/DATA[*]": "@data:*",
"/ENTRY[entry]/data_collection/DATA[*]/@units": "degree",
"/ENTRY[entry]/data_collection/FIELDNAME_errors[*_errors]": "@data:*_errors"
```

For each `*`, the reader gives the names of the measured signals (`["Psi_50deg", "Psi_60deg", ..., "Delta_70deg"]`), so `DATA[*]` becomes one field for each signal. Each of these fields is a link to its slice of `measured_data`, so the numbers are stored only once (see [Learn > Application definitions](appdefs.md) for why it has to be a slice). The reader adds the spectrum, the default plot and the atom types itself, because they depend on what was read. If the ELN file gives a chemical formula but no atom types, the atom types come from the formula.

## Adding a second vendor

1. Add a new parser module under `parsers/` with a subclass of `FileParser` from `pynxtools`. Give it its file extensions and a `matches_file` method that checks the content of the file.
2. Add the parser to `file_parsers` in `EllipsometryReader`.
3. If its data does not fit `config_woollam.json`, add a config file for it to `parser_configs`.
4. Add real vendor example data under `examples/<vendor>/`, following the pattern in [Tutorial > Convert your first ellipsometry dataset](../tutorial/convert_your_first_dataset.md).
