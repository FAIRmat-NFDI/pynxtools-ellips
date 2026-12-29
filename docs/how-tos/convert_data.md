# Convert data from the command line

This is the terse reference version of [Tutorial > Convert your first ellipsometry dataset](../tutorial/convert_your_first_dataset.md) — copy-paste commands, no explanations.

## J.A. Woollam VASE/CompleteEASE `.dat` export + ELN

```shell
pynx convert examples/eln_data.yaml examples/test-data.dat --reader ellips --nxdl NXellipsometry --output SiO2onSi_example.nxs
```

The ELN file adds the metadata that the export does not carry. It can also give the column layout of the `.dat` file (`colnames`, `sep`, `skip` and more). Without it, the reader uses default options that fit a Psi/Delta export of CompleteEASE, so such a file can also be converted on its own. The order of the files does not matter, because the reader always reads the ELN file first. See [Learn > Reader architecture](../learn/architecture.md) for all options.

## What each flag does

- `--reader ellips` — selects the `pynxtools-ellips` reader.
- `--nxdl NXellipsometry` — the application definition the output should conform to.
- `--output <file>.nxs` — where to write the result.
- the `.yaml` file — the ELN metadata, and the layout of the `.dat` file if it is not the default, detected by its extension.
- the `.dat` file — the raw VASE/CompleteEASE export, detected by its extension and its first lines.

## Inspect the result

Open the generated `.nxs` file with [H5Web](https://h5web.panosc.eu/h5wasm){:target="_blank" rel="noopener"}, the VS Code H5Web extension, or any HDF5 viewer.
