function [simulated, outputFile] = makeProfile(inputFile, backend, outputFolder)
% Read game references and run the Simulink models or the equivalent MATLAB calculation.
arguments
    inputFile (1,1) string
    backend (1,1) string {mustBeMember(backend,["simulink","matlab"])} = "simulink"
    outputFolder (1,1) string = ""
end
modelFolder = fileparts(mfilename('fullpath'));
if outputFolder == "", outputFolder = fullfile(fileparts(modelFolder),'Profiles'); end
[inputFolder,stem] = fileparts(inputFile);
if inputFolder == "", inputFolder = pwd; end
commands = readtable(inputFile,'VariableNamingRule','preserve');
metadata = fileread(fullfile(inputFolder,stem+".json"));
t = commands.time_s;
assert(numel(t)>=2 && t(1)==0 && all(abs(diff(t)-.02)<1e-7), ...
    'The command file must start at 0 s and use the game''s 20 ms sample time.');
assert(all(isfinite([commands.angle_ref_deg commands.temp_ref_c]),'all'), ...
    'References must be finite.');
if backend == "simulink"
    buildDigitalTwinModels();
    motor = runTwin(modelFolder,'PawsMotorTwin','motor_command',[t commands.angle_ref_deg]);
    heater = runTwin(modelFolder,'PawsHeaterTwin','heat_command',[t commands.temp_ref_c]);
    motor = sampleOutput(motor,t);
    heater = sampleOutput(heater,t);
else
    [motor,heater] = stepTwins(commands.angle_ref_deg,commands.temp_ref_c);
end
simulated = array2table([t motor(:,1) heater(:,1) motor(:,2:3) heater(:,2:3)], ...
    'VariableNames',{'time_s','angle_deg','temp_c','angular_velocity_deg_s','motor_duty_pct', ...
    'heater_command_pct','heater_delayed_duty_pct'});
if ~isfolder(outputFolder), mkdir(outputFolder); end
outputFile = fullfile(outputFolder,stem+".csv");
writetable(simulated,outputFile);
data = jsondecode(metadata);
data.backend = char(backend);
data.version = 2;
if isfield(data,'nominal_bpm') && isempty(data.nominal_bpm)
    data = rmfield(data,'nominal_bpm');
end
fid = fopen(fullfile(outputFolder,stem+".json"),'w','n','UTF-8');
assert(fid~=-1,'Could not write profile metadata.');
cleanup = onCleanup(@() fclose(fid));
fprintf(fid,'%s\n',jsonencode(data,PrettyPrint=true));
end

function measurement = runTwin(folder,model,var,input)
load_system(fullfile(folder,[model '.slx']));
request = Simulink.SimulationInput(model);
request = setVariable(request,var,input);
request = setModelParameter(request,'StopTime',num2str(input(end,1),12));
result = sim(request);
measurement = result.get('measurement');
end

function output = sampleOutput(signal,time)
count = numel(signal.Time);
if signal.IsTimeFirst
    values = reshape(signal.Data,count,[]);
else
    values = reshape(signal.Data,[],count).';
end
assert(size(values,2)==3,'Rebuild the diagnostics models with buildDigitalTwinModels(true).');
output = interp1(signal.Time,values,time,'nearest','extrap');
end

function [motor,heater] = stepTwins(angleCommands,tempCommands)
count = numel(angleCommands);
motor = zeros(count,3);
heater = zeros(count,3);
temp = 24.78; angle = 0; speed = 0; integral = 0;
delay = zeros(838,1); index = 1;
for k=1:count
    drive = min(.65,max(-.65,.085*(angleCommands(k)-angle)-.019*speed));
    motor(k,:) = [angle speed 100*drive];
    speed = speed+.02*(870*drive-5*speed);
    angle = angle+.02*speed;
    error = tempCommands(k)-temp;
    duty = .085*error+integral;
    commandDuty = min(.8,max(0,duty));
    heater(k,:) = [temp 100*commandDuty 100*delay(index)];
    if (duty<.8 && error>0) || (duty>0 && error<0)
        integral = min(.8,max(0,integral+.0035*error*.02));
    end
    equilibrium = 24.78+79.5836*delay(index);
    temp = temp+(equilibrium-temp)*(1-exp(-.02/144.8239));
    delay(index) = commandDuty;
    index = mod(index,numel(delay))+1;
end
end
