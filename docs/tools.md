# Tools

ATLAS finds these by asking each server when it starts. Tools marked **asks first**
need your approval every time.

## System

CPU, memory, disk, GPU and process information for this computer.

| Tool | What it does | Options |
|---|---|---|
| `get_cpu_usage` | Retrieves CPU utilisation and processor information. | none |
| `get_memory_usage` | Retrieves RAM utilisation information. | none |
| `get_disk_usage` | Retrieves storage utilisation of all available drives. | none |
| `get_running_processes` | Retrieves the programs using the most CPU or memory. Set sort_by to 'cpu' or 'memory'. Processes of the same program are added together. | `limit`, `sort_by` |
| `get_gpu_info` | Retrieves NVIDIA GPU information including utilisation, memory and temperature. | none |

## Network

Network interfaces, connectivity, DNS and traffic information.

| Tool | What it does | Options |
|---|---|---|
| `get_network_interfaces` | Retrieves available network interfaces and their IP addresses. | none |
| `get_local_ip` | Retrieves the local IP address of this computer. | none |
| `get_network_statistics` | Retrieves network traffic statistics: data sent and received by each interface since startup. | none |
| `resolve_hostname` | Resolves a hostname into its corresponding IP addresses. | `hostname` (required) |
| `check_tcp_connectivity` | Tests TCP connectivity to a specified host and port. | `host` (required), `port` (required), `timeout` |
| `check_internet_connection` | Checks whether this computer has a working internet connection, including DNS. | none |
| `ping_host` | Pings a host name or IP address and reports packet loss and round-trip times. | `host` (required), `count` |
| `get_active_connections` | Retrieves active network connections and the programs that own them. | `limit`, `include_listening` |
| `get_ip_configuration` | Retrieves the IP configuration: addresses, default gateway and DNS servers of each active connection. | none |
| `get_dns_information` | Retrieves the configured DNS servers and tests whether a name resolves, with timing. | `test_name` |

## Coding

Source code, tracebacks, tests, dependencies and Git repositories.

| Tool | What it does | Options |
|---|---|---|
| `get_project_structure` | Shows the folder tree of a software project with file counts by type. Leave path empty for the current project. | `path`, `max_depth` |
| `read_source_code` | Reads a source code file with line numbers. Use start_line and max_lines for long files. | `path` (required), `start_line`, `max_lines` |
| `search_code` | Finds text in the Python source files of a project, ignoring case. | `text` (required), `path`, `limit` |
| `find_definitions` | Finds where Python functions and classes are defined. Give a name, or leave it empty to list every definition in a file or project. | `name`, `path`, `limit` |
| `check_python_syntax` | Checks a Python file, or every Python file in a folder, for syntax errors without running it. | `path` |
| `analyse_traceback` | Analyses a Python traceback: the exception, the call chain, and the source code around each of the user's own lines. | `traceback_text` (required) |
| `inspect_dependencies` | Lists a project's declared dependencies and whether each one is installed in its virtual environment. | `path` |
| `get_git_info` | Shows a Git repository's branch, uncommitted changes, recent commits and remotes. | `path`, `commits` |
| `run_tests` | Runs a project's tests with pytest, or unittest if pytest is not installed. Give target to run one file or test. **Asks first.** | `path`, `target`, `timeout_seconds` |
| `run_python_file` | Runs a Python file and returns its output and any traceback. Use it to reproduce a crash. **Asks first.** | `path` (required), `arguments`, `timeout_seconds` |

## Files

Finding, listing and reading local files.

| Tool | What it does | Options |
|---|---|---|
| `search_files` | Finds files and folders by name inside a folder and its subfolders. The pattern may use wildcards, e.g. '*.py' or '*report*'. Leave path empty for the current project. | `pattern` (required), `path`, `limit` |
| `list_directory` | Lists the files and folders directly inside a folder. | `path`, `limit` |
| `read_file` | Reads a text file such as a log, configuration or data file. Use start_line and max_lines for long files; a negative start_line counts from the end, so -100 reads the last 100 lines. | `path` (required), `start_line`, `max_lines` |
| `get_file_metadata` | Retrieves the size, dates and type of a file or folder. | `path` (required) |
| `search_file_content` | Finds text inside files, ignoring case. Give a folder or a single file; file_pattern limits which files are searched, e.g. '*.log'. | `text` (required), `path`, `file_pattern`, `limit` |

## Documents

Reading and summarising PDF, Word, PowerPoint and text documents.

| Tool | What it does | Options |
|---|---|---|
| `read_pdf` | Extracts the text of a PDF. Give first_page and last_page to read part of a long one. | `path` (required), `first_page`, `last_page` |
| `read_document` | Extracts the text of a document: Word (.docx), PowerPoint (.pptx), PDF, Markdown or plain text. Use offset to continue a long document. | `path` (required), `offset` |
| `summarise_document` | Condenses a document of any length for summarising: its headings, key terms, opening and most important sentences in their original order. | `path` (required), `sentences` |

## Notes

- An empty `path` means the current project, which you set in Settings.
- `get_network_statistics` was called `get_network_io` in the first version of the
  network server.
- `get_running_processes` adds up all processes of the same program. CPU use is a
  share of the whole processor, so 100% means every core is busy.
- `summarise_document` does not write the summary itself. It returns the headings, key
  terms and most important sentences, and the model writes the summary from them.
- Scanned PDFs contain pictures instead of text, so they cannot be read.
