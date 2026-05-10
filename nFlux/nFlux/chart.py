"""
This module provides various functions to create and manipulate interactive charts 
using the Plotly and IPyWidgets libraries. The code is organized into the following functions:

chartFigure(): Creates a default chart widget with horizontal subplots
chartSnap(): Creates a figure with bidask chart and orderbook values hover
chartParallel(): Creates a parallel coordinates plot for optimization results
interactFigure(): Creates an interactive chart with a function (that returns new data series in dict form) and sliders (to change parameters)
interactTable(): Creates an interactive table browser

addLines(): Adds lines or markers to a given FigureWidget, handling different line types and layout parameters
updateFigure(): Updates xy-values for specified lines in a given FigureWidget
updateSliders(): Updates slider values for a given set of sliders
chartTrades(): Returns a dictionary with trade markers (enter and exit) for long and short trades
"""

import pandas as pd
import numpy as np
from itertools import repeat
from inspect import getfullargspec
from numpy.typing import NDArray

import plotly.graph_objs as go
from plotly.graph_objs.scattergl import Marker, Line
from plotly.subplots import make_subplots
from plotly_resampler import FigureWidgetResampler

from .backtest import npEquity
from .simulator import TPipeline, TBroker, TBaseFeature


# default chart figure parameters
default_template = 'plotly_white'
default_height = 600
default_margin = dict(l=45, r=15, b=10, t=30, pad=3)
default_legend = dict(x=0.1, y=1, orientation="h",
                      bgcolor='rgba(255, 255, 255, 0)')

default_styles = {
    'Tick': dict(color='gray', opacity=0.25, connectgaps=True),
    'Ask': dict(color='red', opacity=0.25, shape='hv', connectgaps=True),
    'Bid': dict(color='green', opacity=0.25, shape='hv', connectgaps=True),
    'qA': dict(color='red', opacity=0.5, dash='dot', shape='hv', connectgaps=True),
    'qB': dict(color='green', opacity=0.5, dash='dot', shape='hv', connectgaps=True),

    'Signal': dict(color='blue', opacity=0.5, row=2, connectgaps=True),

    'MidPnL': dict(color='darkgray', width=2, opacity=0.4, secondary_y=True, shape='hv', connectgaps=True),
    'RawPnL': dict(color='gray', width=2, opacity=0.4, secondary_y=True, shape='hv', connectgaps=True),
    'Profit': dict(color='blue', width=3, opacity=0.5, secondary_y=True, shape='hv', connectgaps=True),

    'Buy': dict(mode='markers', marker=dict(symbol='triangle-up', size=6, color='green', line_color='darkgreen', line_width=1)),
    'Sell': dict(mode='markers', marker=dict(symbol='triangle-down', size=6, color='red', line_color='darkred', line_width=1)),

    'EnterLong': dict(mode='markers', marker=dict(symbol='triangle-up', size=6, color='green', line_color='darkgreen', line_width=1)),
    'ExitLong': dict(mode='markers', marker=dict(symbol='x', size=5, color='green', line_color='darkgreen', line_width=1)),
    'EnterShort': dict(mode='markers', marker=dict(symbol='triangle-down', size=6, color='red', line_color='darkred', line_width=1)),
    'ExitShort': dict(mode='markers', marker=dict(symbol='x', size=5, color='red', line_color='darkred', line_width=1))
}

# default grid parameters
grid_options = {
    'editable': False,
    'forceFitColumns': True,
    'multiSelect': False,
    'rowHeight': 26,
    'maxVisibleRows': 6
}


def addLines(fig: go.FigureWidget, **lines):
    """Add line(s) or linestyle(s) to the figure"""

    for line_name in lines:
        line = lines[line_name]

        # check for contiguous state and fix it, if necessary
        if isinstance(line, np.ndarray) and not line.flags['C_CONTIGUOUS']:
            line = np.ascontiguousarray(line)
        if isinstance(line, pd.Series) and not line.values.flags['C_CONTIGUOUS']:
            line = np.ascontiguousarray(line.values)

        # if there is only one value specified - interpret as Y series
        if type(line) != dict:
            line = {'hf_y': line}

        # if predefined name specified - fill missed attributes from default_styles
        line = {**default_styles.get(line_name, {}), **line}

        # layout parameters can be redefined in the 'lines' parameters also
        if line_name == 'layout':
            for param_name in line:
                fig.layout[param_name] = line[param_name]
        else:
            if line.get('mode') == 'markers':
                line_class = Marker
            elif line.get('mode') == 'candlestick':
                line_class = go.Candlestick
            elif line.get('mode') == 'bar':
                line_class = go.Bar
            else:
                line_class = Line

            trace_dict = {}  # parameters not belong to the Line will be moved to upper-levels
            scatter_dict = {}
            line_dict = {}
            for param in line:
                if param in getfullargspec(line_class).args:
                    line_dict[param] = line[param]
                elif param in getfullargspec(go.Scattergl).args:
                    scatter_dict[param] = line[param]
                else:
                    trace_dict[param] = line[param]

            name = 'marker' if line_class == go.scattergl.Marker else 'line'
            if len(line_dict) > 0:
                scatter_dict[name] = line_dict
            if 'row' in trace_dict and 'col' not in trace_dict:
                trace_dict['col'] = 1

            if line_class == go.Candlestick:
                if 'x' not in line_dict:
                    line_dict['x'] = np.arange(len(line_dict['open']))
                if 'row' in trace_dict:
                    line_dict['row'] = trace_dict['row']
                    line_dict['col'] = 1
                fig.add_candlestick(name=line_name, **line_dict)

            elif line_class == go.Bar:
                if 'x' not in line_dict:
                    line_dict['x'] = np.arange(len(line_dict['y']))
                if 'row' in trace_dict:
                    line_dict['row'] = trace_dict['row']
                    line_dict['col'] = 1
                fig.add_bar(name=line_name, **line_dict)

            else:
                fig.add_trace(go.Scattergl(name=line_name, **
                              scatter_dict), limit_to_view=True, **trace_dict)


def getRowCount(**lines) -> int:
    """Calculated rowcount based on max 'row=x' parameter values"""
    row_count = 1
    for value in lines.values():
        if isinstance(value, dict) and 'row' in value:
            row_count = max(row_count, value['row'])
    return row_count


def chartFigure(height: int = default_height, rows: int = 1, title: str = None,
                template: str = default_template, equal: bool = False, shared_xaxes: bool = True,
                **lines) -> FigureWidgetResampler:
    """Create interactive dynamic chart widget with horizontal subplots"""

    rows = max(getRowCount(**lines), rows)
    if rows > 1:
        if equal:
            k = 1 / rows
            row_heights = list(repeat(k, rows))
        else:
            aux = rows - 1   # auxiliary rows count
            k = 0.1 + 0.1 * rows  # ratio of auxiliary rows
            row_heights = [1 - k] + list(repeat(k/aux, aux))
    else:
        row_heights = None

    specs = list(repeat([{"secondary_y": True}], rows))
    fig = FigureWidgetResampler(
        make_subplots(rows=rows, cols=1, row_heights=row_heights, vertical_spacing=0.01,
                      shared_xaxes=shared_xaxes, specs=specs))

    fig.update_layout(autosize=True, height=height, template=template, title=title,
                      legend=default_legend, margin=default_margin)

    if lines is not None:
        addLines(fig, **lines)

    if rows > 1:
        fig.update_xaxes(spikemode='across+marker',
                         spikedash='dot', spikethickness=2, spikesnap='cursor')
        fig.update_traces(xaxis=f'x{rows}')

    for i in range(rows, 0, -1):  # disable all range sliders
        fig.update_xaxes(row=i, col=1, rangeslider_visible=False)

    return fig


def _fmt(prices, sizes, price_step: float = 0.0001):
    decimals = max(0, int(round(-np.log10(price_step)))) if price_step > 0 else 1
    return '<br>'.join([f'{p:8.{decimals}f}{s:8.0f}' for p, s in zip(prices, sizes)])

def getHoverText(P, vP, price_step: float = 0.0001):
    """returns hover text for specified prices and sizes"""
    hovertext = [_fmt(p, vp, price_step=price_step) for p, vp in zip(P.T, vP.T)]
    return hovertext


def chartSnap(ts, A, vA, B, vB,
              height: int = default_height, 
              rows: int = 1, 
              title: str = None, 
              price_step: float = 0.0001,
              **lines) -> FigureWidgetResampler:

    """Creates figure with bidask chart and orderbook values hover"""
    ask_hovertext = getHoverText(A[::-1], vA[::-1], price_step=price_step)
    bid_hovertext = getHoverText(B, vB, price_step=price_step)
    fig = chartFigure(height=height, rows=rows, title=title,
        Ask=dict(mode='lines', x=ts, y=A[0], text=ask_hovertext, hoverinfo='text'),
        Bid=dict(mode='lines', x=ts, y=B[0], text=bid_hovertext, hoverinfo='text'),
        layout=dict(hoverlabel=dict(font_size=9, font_family="monospace"), hovermode="x"),
        **lines
    )
    return fig

def getDesc(feature) -> str:
    """Returns the feature's output description line"""
    tab = '  '
    dtype = feature.out_dtype[feature.name]
    output = feature.output[feature.name]
    row = output[0] if dtype.ndim == 0 else output[0][0]
    descr = feature.out_dtype.descr[0][1]
    padding = max([len(str(value)) for value in row])
    fields = tab + tab.join([f'{value:>{padding}} ({name}, {dtype}),<br>' for value, (name, dtype) in zip(row, descr)])
    metadata = feature.out_dtype.fields[feature.name][0].base.metadata
    dtype_name = metadata['name'] if metadata else dtype.name
    return f'<b>{feature}<br>{feature.update_count:,} ⮕ {feature.ready_count:,}</b><br>dtype={dtype_name}:<br>{fields}'


def getIndex(Pipeline: TPipeline, feature: TBaseFeature) -> int:
    return Pipeline.Features.index(feature)


def chartPipeline(Pipeline: TPipeline, height=400) -> go.FigureWidget:
    """Interactive pipeline chart"""

    source = [getIndex(Pipeline, feature.source) for feature in Pipeline.Features[1:]]
    target = [getIndex(Pipeline, feature) for feature in Pipeline.Features[1:]]
    weights = [10] * len(source)

    # add broker back-links to strategies
    for feature in Pipeline.Features:
        if hasattr(feature, 'Broker') and feature.Broker:
            broker_target = getIndex(Pipeline, feature)
            broker_index = getIndex(Pipeline, feature.Broker)
            target.append(broker_target)
            source.append(broker_index)
            weights.append(2)

    # add the final link from Executor to Broker if not yet added
    if isinstance(Pipeline.Features[-1], TBroker):
        missed_source = len(Pipeline.Features) - 2
        missed_target = len(Pipeline.Features) - 1
        found = False
        for s, t in zip(source, target):
            if s == missed_source and t == missed_target:
                found = True
                break

        if not found:
            source.append(missed_source)
            target.append(missed_target)
            weights.append(10)

    fig = go.FigureWidget(go.Sankey(
        node=dict(
            thickness=40,
            line=dict(color="black", width=1),
            label=[getDesc(feature) for feature in Pipeline.Features],
        ),
        link=dict(
            arrowlen=32,
            source=source,  
            target=target,
            value=weights,
            color="papayawhip"
    )))

    fig.update_layout(height=height,
        title_text="<b>Pipeline Flux chart</b>",
        font_size=9,
        font_family="Monospace",
        font_color="#3f3f3f",
        hovermode=False,
        margin=dict(l=25, r=25, b=10, t=40, pad=3)
    )
    return fig


def chartEquity(Deals: NDArray, Spread: NDArray=None, height=500, title: str=None, **lines):
    """Draw deals chart with equity, position curve and optional spread or other charts"""
    buys, sells = Deals['Size'] > 0, Deals['Size']  < 0
    eq = npEquity(Deals, Spread, fee=0)

    if Spread is None:
        # draw deals chart without DateTime axis (by ordinal deal number)
        pos = np.arange(len(Deals))
        return chartFigure(height=height, title=title,
            Tick=Deals['Price'],
            Profit=eq,
            Pos=dict(y=Deals['Size'].cumsum(), row=2, connectgaps=True, shape='hv'),
            Buy=dict(x=pos[buys], y=Deals[buys]['Price']),
            Sell=dict(x=pos[sells], y=Deals[sells]['Price']),
            **lines
        )
    else:
        # draw deals chart with DateTime axis
        return chartFigure(height=height, title=title,
            Bid=dict(x=Spread['DateTime'], y=Spread['BidPrice']),
            Ask=dict(x=Spread['DateTime'], y=Spread['AskPrice']),
            Profit=dict(x=Spread['DateTime'], y=eq),
            Pos=dict(x=Deals['DateTime'], y=Deals['Size'].cumsum(), row=2, connectgaps=True, shape='hv'),
            EnterLong=dict(x=Deals[buys]['DateTime'], y=Deals[buys]['Price']),
            EnterShort=dict(x=Deals[sells]['DateTime'], y=Deals[sells]['Price']),
            **lines
        )
