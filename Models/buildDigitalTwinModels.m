function buildDigitalTwinModels(force)
% Build the local RAS 550 reference models without editing team models.
arguments
    force (1,1) logical = false
end
folder = fileparts(mfilename('fullpath'));
makeModel(folder,'PawsMotorTwin','motor_command',[0;0],motorScript(),force);
makeModel(folder,'PawsHeaterTwin','heat_command',[24.78;0;zeros(838,1)],heaterScript(),force);
end

function makeModel(folder,name,inputName,initial,source,force)
file = fullfile(folder,[name '.slx']);
assignin('base',inputName,[0 initial(1);10 initial(1)]);
if isfile(file)
    load_system(file);
    block = [name '/Song reference'];
    if force
        assert(strcmp(get_param(name,'Dirty'),'off'),'Save the open model before rebuilding.');
        updateStep([name '/Digital twin step'],source);
    end
    needsSave = ~strcmp(get_param(block,'OutputAfterFinalValue'),'Holding final value');
    if needsSave
        set_param(block,'OutputAfterFinalValue','Holding final value');
    end
    if force || needsSave
        save_system(name,file);
    end
    return
end
new_system(name);
cleanup = onCleanup(@() close_system(name,0));
set_param(name,'SolverType','Fixed-step','Solver','FixedStepDiscrete', ...
    'FixedStep','0.02','StartTime','0','StopTime','10');
add_block('simulink/Sources/From Workspace',[name '/Song reference'], ...
    'VariableName',inputName,'SampleTime','0.02','Interpolate','off', ...
    'OutputAfterFinalValue','Holding final value','Position',[45 65 140 100]);
step = [name '/Digital twin step'];
add_block('simulink/User-Defined Functions/MATLAB Function',step,'Position',[220 60 375 140]);
updateStep(step,source);
add_block('simulink/Discrete/Unit Delay',[name '/State'], ...
    'InitialCondition',mat2str(initial),'SampleTime','0.02','Position',[435 24 520 54]);
add_block('simulink/Sinks/To Workspace',[name '/Simulated measurement'], ...
    'VariableName','measurement','SaveFormat','Timeseries','Position',[455 115 595 153]);
add_line(name,'Song reference/1','Digital twin step/1','autorouting','on');
add_line(name,'Digital twin step/1','State/1','autorouting','on');
add_line(name,'State/1','Digital twin step/2','autorouting','on');
add_line(name,'Digital twin step/2','Simulated measurement/1','autorouting','on');
save_system(name,file);
end

function updateStep(path,source)
charts = sfroot;
chart = charts.find('-isa','Stateflow.EMChart','Path',path);
chart.Script = char(strjoin(source,newline));
end

function lines = motorScript()
lines = [
    "function [next, measurement] = step(command, state)"
    "angle = state(1); speed = state(2);"
    "duty = min(.65,max(-.65,.085*(command-angle)-.019*speed));"
    "speed = speed+.02*(870*duty-5*speed);"
    "next = [angle+.02*speed;speed];"
    "measurement = [angle;state(2);100*duty];"
    "end"
];
end

function lines = heaterScript()
lines = [
    "function [next, measurement] = step(command, state)"
    "temp = state(1); integral = state(2);"
    "error = command-temp;"
    "duty = .085*error+integral;"
    "if (duty<.8 && error>0) || (duty>0 && error<0)"
    "    integral = min(.8,max(0,integral+.0035*error*.02));"
    "end"
    "equilibrium = 24.78+79.5836*state(3);"
    "updated = temp+(equilibrium-temp)*(1-exp(-.02/144.8239));"
    "commandDuty = min(.8,max(0,duty));"
    "next = [updated;integral;state(4:end);commandDuty];"
    "measurement = [temp;100*commandDuty;100*state(3)];"
    "end"
];
end
