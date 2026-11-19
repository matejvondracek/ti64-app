function headless()
% HEADLESS  Make every figure of this MATLAB session invisible (engine without desktop, phase 6.7 fix 2).
%   Sets the root DefaultFigureVisible to 'off'. MTEX's mtexFigure resets a figure's Visible to that default, so
%   without this, plotting an IPF key / pole figure into an invisible figure made it visible, which in a -nodesktop
%   engine starts a MATLAB window process and crashed MATLAB when that start failed (report 1922).
%   The app never uses the clipboard (no copygraphics / clipboard); figures are written with exportgraphics / print.
set(groot, 'DefaultFigureVisible', 'off');
end
