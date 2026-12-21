# Agentic image search
Find cloud free Sentinel 2 coverage using CEDA archive and agentic analysis process

## Aims of project
It is often difficult to find cloud free coverage from Sentinel 2. In other work (see below), we have used:
- The cloud percentage metadata in an image tile
- The s2cloudless mask that is available as a mask layer for each image in the CEDA archive
- A thresholding on blue band pixels - bright blue pixels can indicate cloud missed by above

Even with these filters there are often still cloudy pixels. The aim of this project is to use a modern LLM to do a final check and to coordinate the process of building a cloud free mosaic for the area of interest. 

**Note: ** We are not simple sifting for whole cloud free image tiles, as these rarely exist in Scotland, but the aim should be able to select the cloud and cloud shadow free subsections of images to build full visually acceptable cloud free coverage - or confidentally state it is not possible within the specified date range.

## Other projects to build on
We should use CEDA for the imagery and make use of my [existing repo](https://github.com/tomwilsonsco/ceda_sentinel) for searching Sentinel imagery from CEDA.

The app and its search functionality can be based on what was done in [eo-change-viewer](https://github.com/sg-data-science/eo-change-viewer). Access to this repo might be restricted on GitHub, so it has been cloned into a gitignored sub-directory: eo-change-viewer/ 

The difference in this project is we are not focussed on planning, plus at this stage we are not focussed on change detection, just one off coverage search, however the search extent will be larger.

## Components of process
### Docker
I would like to use Docker and as we are in VS Code, a .devcontainer/devcontainer.json

### App
A web mapping app, using Dash Leaflet. It can use base maps same as eo-change-viewer

### Search database
When the user specifies a date range and an extent the search can begin, but it should start with searching its own internal database of previous successful cloud free searches - spatial extent and date. This could be a Spatial Duck DB or similar suitable for running within the repository.

### Possibly we will need to write the image arrays
We should consider the most processing efficient way of writing the image arrays to temporary storage for display on web map / download. We can assume use of RGB bands only to begin with. Future work will likely want to add the ability to download NIR and SWIR bands too.

### Download tiff
We will not store previous images, just positive search results. The web app will allow user to download the current search result displayed in the browser as a geotiff file, if successful, but not previous search results. We can assume we are working just with RGB bands as a proof of concept.

### Search components
User should be able to draw a search rectangle or upload an AOI geopackage or shapefile. When they upload if there are multiple polygons they are asked which to use for search. User can specify from and to date range. I suggest we restrict the max time window to one year for speed of search/processing.

### LLM chat
I do not think there needs to be an open chat dialogue within the app. User has date range and extent inputs. Once search is done it would be good to see the results and possibly some sort of report from what the agents could find to satisfy the query.

## Agentic search tools
We can have a suite of tools available to the agents in order to build the mosaic. Many of the CEDA Sentinel ones can be used from [eo-change-viewer](https://github.com/sg-data-science/eo-change-viewer). There will need to be a way the agents can view the images for their onw visual check. There will need to be tools for typical spatial operations - clip, intersect.

## Agentic goal
The agents should be looking to find cloud free coverage for the search extent, within the date range, or report if it does not exist. However, rather than just taking the first that satisfies the cloud-free criteria, they should work to these goals:
1. The extent is covered by as few separate tiles/ acquisition dates as possible.
2. The dates are as close to the mid point of the specified date range as possible. 

## LLM experimentation
We can initially use openrouter LLMs and experiment with the most cost effective options. The ideal would be to use open source LLMs, but often find these are slower. There should be some evaluations - so we can objectively compare LLMs and options. Possibly different agentic roles can use different LLMs - stronger LLM for coordinate, weaker for image search. Some of the evaluations can be based on certain searches having an optimal answer (which images, which coverage to build the mosaic), but can also consider time taken and cost.

## Goals for project
This is as much a learning project - agentic tools, orchestration, harness - as it is producing a useful production tool. Rather than building lots of bespoke functionality, I would prefer using (and gaining exposure to, experience in) industry standard tools, frameworks for agentic AI - this applies to how the tools are exposed to the agents, how their activities are traced or monitored, how we run evals and review the results. 

## Code
We should use Python. Formatting with black and checks with ruff.