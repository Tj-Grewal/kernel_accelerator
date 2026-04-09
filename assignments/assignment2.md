
Assignment 2 - Analyzing Branch Predictors
Assignment 2 - Analyzing Branch Predictors
Github clone link
Goals
Champsim Simulator
Add your own branch predictor
450/750 Students
Report preparation
Check yourself
1. Static approaches Q1 and Q2
Q1. Which of these two policies is more accurate (has fewer mis-predictions)?
Q2. Based on common programming idioms, what might explain the above result?
2. Bimodal predictor
Q3. Bimodal table size 28,210,212,216,220,224
 vs accuracy. On the y-axis, plot “accuracy” (larger is better)
Q4. Pareto optimality: Given a large enough predictor, what is the best accuracy obtainable by the bimodal predictor?
Q5. How large must the predictor be to improve accuracy by 2x compared to the better of always taken and always not taken (cutting misprediction rate in half)? Give the predictor size both in terms of number of counters as well as bytes.
Q6. What is the smallest predictor table size which is within 3%, 5%, 10% accuracy difference of the 224
 size.
450 Students
Global predictor
Q7. Global table size 212,216,220,224
 vs accuracy. Keep the number of PC bits fixed to 10 and vary the GH bits to increase the table size. Plot accuracy.
Q8. Global table size 212
, 216
, 220,224
 vs accuracy. Keep the number of GH bits fixed to 10 and vary the PC bits to increase the table size. Plot accuracy. Which size performed best?
Q9. For predictor 224
 what is the accuracy obtained when GH = 10 bits?
Q10. For the same table size. (212
, 216
, 220
, 224
) which branch predictor performed better; bimodal or global?
Q11. Explain why global maybe sometimes more accurate then bimodal. Explain why bimodal may sometimes be more accurate than global?
Local predictor
Q12. Vary table 2 size (212
, 216
, 220
, 224
) and keep the number of PC bits fixed to 10 and vary the LH bits to increase the table size. Plot the accuracy for different configurations.
Q13. Fix table 2 size to 216
 i.e., number of LH bits = 16. Vary table 1 size from 26
 to 212
 in powers of 2. Plot accuracy for different configurations.
Tournament predictor (Optional)
Q14. (Optional). How does the tournament predictor’s accuracy compare to bimodal, local, and global? Is the tournament predictor successful in meeting its goal? Try the following configurations (bimodal=212
, local=212
, global = 212
, tournament = 3×212
). For local and global predictors, use PC and LH bits used in previous questions.
Q15 (Optional). Does the tournament predictor improve the overall peak (best-case) accuracy? If so, why? If not, what are the benefits of the tournament predictor?
Fairer Size for Tournament Predictor
Q16 (Optional). Compare the old and new tournament predictor data. What was the impact of moving to the smaller (fairer) table sizes?
Q17 (Optional). Once adjusted to be a fair-size comparison, does the tournament predictor succeed in its goal of outperforming both predictors compared to global 2n
 or local (Table 1: 256 entries, each entry n bits, Table 2: 2n
) ?
750 Students
TAGE predictor
Q18. Plot the accuracy of three TAGE configurations against the bimodal predictor.
Q19. In configuration 2 change T1-T7 size to 512 entries. Increase T8,T9 to 4K entries. Does accuracy improve or not?
Q20. Create a histogram for worst-performing branches. What is the accuracy on the top-20 branches with worse-accuracy?
Grading criteria
PDF Submission Canvas
Acknowledgments
Github clone link
Github clone

Goals
In this assignment you will explore the effectiveness of branch direction prediction (taken vs not taken) on an actual program. Your task is to use the spec 2017 benchmarks traces to evaluate the effectiveness of a few real-life branch prediction schemes. The objective is to compare different branch prediction algorithms in a common framework. Predictors will be evaluated for conditional branches.

Champsim Simulator
ChampSim is a trace-based function-first simulator used for microarchitecture studies.

ChampSim Model

ChampSim takes five parameters: Branch predictor, L1D prefetcher, L2C prefetcher, LLC replacement policy, and the number of cores (We will only be conducting single core). For example,

cd $REPO
#  builds a single-core processor with bimodal branch predictor, no L1/L2 data prefetchers, and the baseline LRU replacement policy for the LLC
 ./build_champsim.sh bimodal no no no no lru 1

# Link to spec 2017 traces
export TRACE_DIR=/data/dpc3_traces/
./run_champsim.sh bimodal-no-no-no-no-lru-1core 1 10 600.perlbench_s-210B.champsimtrace.xz
# This will take about 1-2minutes
# When debugging try at most 1 million instruction trace before moving onto longer traces.
# Result file will be "results_${N_SIM}M" as a form of "${TRACE}-${BINARY}-${OPTION}.txt".
Param	Description
1	number of instructions for warmup (1 million)
10	number of instructions for detailed simulation (10 million)
Results file

$ cat results_10M/600.perlbench_s-210B.champsimtrace.xz-bimodal-no-no-no-no-lru-1core.txt

CPU 0 Bimodal branch predictor

Warmup complete CPU 0 instructions: 1000001 cycles: 401571 (Simulation time: 0 hr 0 min 4 sec)

Heartbeat CPU 0 instructions: 10000000 cycles: 7410810 heartbeat IPC: 1.34938 cumulative IPC: 1.28402 (Simulation time : 0 hr 0 min 32 sec)

CPU 0 Branch Prediction Accuracy: 97.771% MPKI: 3.658 Average ROB Occupancy at Mispredict: 83.3361

Branch types
NOT_BRANCH: 8358572 83.5857%
BRANCH_DIRECT_JUMP: 200075 2.00075%
BRANCH_INDIRECT: 64447 0.64447%
BRANCH_CONDITIONAL: 1196085 11.9609%
BRANCH_DIRECT_CALL: 83309 0.83309%
BRANCH_INDIRECT_CALL: 6936 0.06936%

Branch misprediction for individual branch types
BRANCH_DIRECT_JUMP: 245 0.122454%
BRANCH_INDIRECT: 20 0.0310333%
BRANCH_CONDITIONAL: 45785 3.82792%                    # <-- We use misprediction rate conditional branches only
BRANCH_DIRECT_CALL: 141 0.169249%
BRANCH_INDIRECT_CALL: 10 0.144175%
BRANCH_RETURN: 121 0.134078%
BRANCH_OTHER: 0 -nan%
Add your own branch predictor
cp branch/branch_predictor.cc branch/mybranch.bpred
Each branch predictor needs to atleast implement 3 handlers

// bimodal.pred
// Initialize the state of your branch predictor
void O3_CPU::initialize_branch_predictor()
{
  // Initialize values to not taken
}

// Invoked on conditional branch by the pipeline
uint8_t O3_CPU::predict_branch(uint64_t ip)
{
  // if return 1; branch is taken
  // if return 0; branch is not-taken
}

// A useful C++ std function is std::clamp.
// Update/Repair
void O3_CPU::last_branch_result(uint64_t ip, uint8_t taken)
{
  // Change the counter values.
  // Deallocate/allocate entries if required.
}
# Everytime you change the pred file. Remember to rebuild
 ./build_champsim.sh mybranch no no no no lru 1
450/750 Students
Report will be prepared in markdown. For each of the questions below experiment with 10 million instructions from the benchmarks listed.

450 students can do in groups of up to two students.
Only one person has to create the repository. You can add the other person in settings after you create the repository.
Report preparation
Reports will be prepared in markdown (REPORT.md in the root of your repository)
You can export markdown to pdf using markdown vistual studio to pdf
Report files will be named REPORT.md and REPORT.pdf
REPORT.pdf should be submitted on Canvas.
We will be using the following traces to experiment with different branch predictors and configurations:

600.perlbench_s-210B.champsimtrace.xz
602.gcc_s-734B.champsimtrace.xz
625.x264_s-18B.champsimtrace.xz
641.leela_s-800B.champsimtrace.xz
648.exchange2_s-1699B.champsimtrace.xz
Check yourself
Do not proceed without comprehending these bullets. Refresh the material below and fix an instructor OH if you are not able to answer any of these questions.

Do you know how to mask and extract bits from address ? If not familiar, watch 295 video
Do you know what is a direct mapped cache ?
If a hardware table is indexed by a K-bit index, how many entries does the table have ?
Do you know how to implement a saturation counter (e.g., 2-bit up/down saturating counter)?
Do you know how to implement a state machine like the one on Slide 7 of Week2’s Lecture Notes?
Why do we skip the least significant two bits in the branch PC when indexing into a branch prediction table ?
What is the difference between global branch history and local branch history ?
Why does aliasing happen in branch predictors ?
How do you implement an N bit shift buffer ? C++ rotate
1. Static approaches Q1 and Q2
Before looking at dynamic branch prediction, we are going to implement simple static branch prediction policies of

always predict taken taken.pred
always predict not taken not-taken.pred. (You can implement these two prediction policies by following the instructions under Add your own branch predictor section)

calculate the mis-prediction rate (that is, the percentage of conditional branches that were mis-predicted) for these two simple schemes. To answer the following questions, plot the mis-prediction statistics for all the benchmarks using either bar or line charts.
Q1. Which of these two policies is more accurate (has fewer mis-predictions)?
Q2. Based on common programming idioms, what might explain the above result?
You can use excel or matplotlib to generate the plots: see here for line plots:

Grouped bar charts in Matplotlib Simple plot tutorial using Matplotlib

2. Bimodal predictor
The simplest dynamic branch direction predictor is an array of 2n
 two-bit saturating counters. Each counter includes one of four values: strongly taken (T), weakly taken (t), weakly not taken (n), and strongly not taken (N).

This has already been provided to you at branch/bimodal.pred

Saturating counter
16384 entries
2 bit counter
counter value init = 0

Prediction: To make a prediction, the predictor selects a counter from the table using using the lower-order n bits of the instruction’s address (its program counter value). The direction prediction is made based on the value of the counter.

Training: After each branch (correctly predicted or not), the hardware increments or decrements the corresponding counter to bias the counter toward the actual branch outcome (the outcome given in the trace file). As these are two bit saturating counters, decrementing a minimum counter or incrementing a maxed out counter should have no impact.

Q3. Bimodal table size 28,210,212,216,220,224
 vs accuracy. On the y-axis, plot “accuracy” (larger is better)
Q4. Pareto optimality: Given a large enough predictor, what is the best accuracy obtainable by the bimodal predictor?
Q5. How large must the predictor be to improve accuracy by 2x compared to the better of always taken and always not taken (cutting misprediction rate in half)? Give the predictor size both in terms of number of counters as well as bytes.
Q6. What is the smallest predictor table size which is within 3%, 5%, 10% accuracy difference of the 224
 size.

450 Students
Bimodal predictor maintain a 2-bit saturating counter for each entry (or use 10 branch PC bits to index into one of 1024 counters) – captures the recent ``common case’’ for each branch. Here we try to take advantage of additional information. Intuition 0 (Not taken), 1 (taken)

If a branch recently went NTTTT, expect N; if it recently went TTTNT, expect T; can we have a separate counter for each case?
You task is to build correlating predictors or two-level branch predictor. We will build two kinds. Those that take advantage of global history and those that take advantage of local history and then conduct a tournament between the two.

Instead of maintaining a counter for each branch to capture the common case

Maintain a counter for each branch and surrounding pattern
If the surrounding pattern belongs to the branch being predicted, the predictor is referred to as a local predictor
If the surrounding pattern includes neighboring branches, the predictor is referred to as a global predictor
Global predictor
Instead of using only the PC to predict if a branch is taken or not, the global predictor uses the last N branches. For instance, if the last N branches were TNTNTN, you might predict the next branch would be taken.

The global history register consists of GH bits
You obtain the bottom PC bits from instruction pointer and concatenate the two (PC+GH bits).
This is capable of addressing a table with 2PC+GH
 entries.
Each entry is a 2 bit saturating counter.
The rest of the implementation is similar.

increment entry if branch T
decrement entry if branch N
refer to entry for prediction.
Q7. Global table size 212,216,220,224
 vs accuracy. Keep the number of PC bits fixed to 10 and vary the GH bits to increase the table size. Plot accuracy.
Q8. Global table size 212
, 216
, 220,224
 vs accuracy. Keep the number of GH bits fixed to 10 and vary the PC bits to increase the table size. Plot accuracy. Which size performed best?
Q9. For predictor 224
 what is the accuracy obtained when GH = 10 bits?
Q10. For the same table size. (212
, 216
, 220
, 224
) which branch predictor performed better; bimodal or global?
Q11. Explain why global maybe sometimes more accurate then bimodal. Explain why bimodal may sometimes be more accurate than global?
Local predictor
A two-level predictor that only keeps local histories at the first level. There are two tables.

Table 1: Local history table. Indexed by PC bits. Maintains LH bits of local histories for each PC. The size of the local table is 2PC
. Each entry tracks the most recent LH
 taken/not-taken of the particular tag.

Table 2: Indexed based on history from the first table. Total entries = 2LH
. Each entry is a 2-bit counter.


Check yourself What is the total size of the local table ?

Q12. Vary table 2 size (212
, 216
, 220
, 224
) and keep the number of PC bits fixed to 10 and vary the LH bits to increase the table size. Plot the accuracy for different configurations.
Q13. Fix table 2 size to 216
 i.e., number of LH bits = 16. Vary table 1 size from 26
 to 212
 in powers of 2. Plot accuracy for different configurations.
Tournament predictor (Optional)
This part of the homework is optional. Extra credit will be given to students who complete this part.

From the previous data, you can see that neither global or local is always best. To remedy this situation, we can use a hybrid predictor that tries to capture the best of both style of predicts. A tournament predictor consists of three tables. The first and second tables are just normal global and local predictors. The third table is a chooser table that predicts whether the global or local predictor will be more accurate.

The basic idea is that some branches do better with a global predictor and some do better with a local predictor. So, the chooser is a table of two-bit saturating counters indexed by the low-order bits of the PC that determines which of the other two table’s prediction to return. For the choose, the two-bit counter encodes: strongly prefer global (B), weakly prefer global (b), weakly prefer local (g), and strong prefer local (G).


Let’s compare the tournament predictor’s accuracy versus the data from its two constituent predictors (using the data from the previous question). For now, let’s compare a 2n
 counter local (or global) versus a tournament predictor with three 2n
 counter tables. (We’ll make the comparison more fair in terms of a ``same number of bits’’ comparison in a moment.) As above for the local predictor, the local component of the tournament predictor should use a history length equal to the number of index bits (log of the table size). The graph will have three lines total.

Q14. (Optional). How does the tournament predictor’s accuracy compare to bimodal, local, and global? Is the tournament predictor successful in meeting its goal? Try the following configurations (bimodal=212
, local=212
, global = 212
, tournament = 3×212
). For local and global predictors, use PC and LH bits used in previous questions.
Q15 (Optional). Does the tournament predictor improve the overall peak (best-case) accuracy? If so, why? If not, what are the benefits of the tournament predictor?
Fairer Size for Tournament Predictor
In the previous question, the tournament predictor was given the unfair advantage of having three times the storage. In this question, run another set of experimental data in which all the predictors at the same location on the x-axis have the same storage capacity. To do this, compare let total entries be 2n
 for tournament predictor with the following three table sizes:

Global table size : 2n−1
Local table 2 size : 2n−2
 Local table 1 size : 28
 entries, n-2 bits per entry.
Chooser table size : 2n−2
 2 bit counters.
Total ≃
 a 2n
 global or local. Vary n = 12,16,20,24

Q16 (Optional). Compare the old and new tournament predictor data. What was the impact of moving to the smaller (fairer) table sizes?
Q17 (Optional). Once adjusted to be a fair-size comparison, does the tournament predictor succeed in its goal of outperforming both predictors compared to global 2n
 or local (Table 1: 256 entries, each entry n bits, Table 2: 2n
) ?