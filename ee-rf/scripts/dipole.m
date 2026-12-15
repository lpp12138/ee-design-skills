% Free-space, center-fed PEC strip dipole. Run in a fresh working directory.
pkg load csxcad;
pkg load openems;
args = argv();
tip = str2double(args{1});       % half of overall length in mm
step = str2double(args{2});      % maximum free-space cell in mm
extent = str2double(args{3});    % half of computational box in mm
f0 = 299792458 / (4 * tip * 1e-3);
fdtd = InitFDTD('NrTS', 12000, 'EndCriteria', 1e-5);
fdtd = SetGaussExcite(fdtd, f0, 0.5*f0);
fdtd = SetBoundaryCond(fdtd, repmat({'PML_8'}, 1, 6));

csx = InitCSX();
mesh.x = SmoothMeshLines([-extent -1 1 extent], step, 1.35);
mesh.y = SmoothMeshLines([-extent 0 extent], step, 1.35);
mesh.z = SmoothMeshLines([-extent -tip -1 1 tip extent], step, 1.35);
csx = DefineRectGrid(csx, 1e-3, mesh);
csx = AddMetal(csx, 'strip');
csx = AddBox(csx, 'strip', 10, [-1 0 -tip], [1 0 -1]);
csx = AddBox(csx, 'strip', 10, [-1 0 1], [1 0 tip]);
[csx, port] = AddLumpedPort(csx, 5, 1, 50, [-1 0 -1], [1 0 1], [0 0 1], true);
WriteOpenEMS('model.xml', fdtd, csx);
status = system('openEMS model.xml --numThreads=2');
if status != 0
  error('openEMS solver failed');
endif
freq = linspace(0.65*f0, 1.25*f0, 241);
port = calcPort(port, '.', freq, 'RefImpedance', 50);
gamma = port.uf.ref ./ port.uf.inc;
if any(!isfinite(gamma))
  error('Invalid reflection coefficient');
endif
fid = fopen('dipole.s1p', 'w');
fprintf(fid, '! PEC strip dipole, length %g mm, gap 2 mm, width 2 mm, max cell %g mm, box half-width %g mm\n', 2*tip, step, extent);
fprintf(fid, '# Hz S RI R 50\n');
fprintf(fid, '%.12g %.12g %.12g\n', [freq(:), real(gamma(:)), imag(gamma(:))].');
fclose(fid);
