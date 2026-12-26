// Combinational ALU. It has no clock and no reset.
//
// carry is the carry out of an addition. For a subtraction it is high when
// there is no borrow (a >= b, unsigned). overflow is for signed operands.
// Both are low for the other operations. WIDTH must be a power of two.
module alu
    import alu_pkg::*;
#(
    parameter int WIDTH = 32
) (
    input  alu_op_t          op,
    input  logic [WIDTH-1:0] a, b,
    output logic [WIDTH-1:0] result,
    output logic             zero, carry, overflow
);

    logic [WIDTH-1:0]         b_operand;
    logic [WIDTH-1:0]         sum;
    logic                     sum_carry;
    logic                     sum_overflow;
    logic                     subtract;
    logic [$clog2(WIDTH)-1:0] shift;

    // One adder does both: a - b is a + ~b + 1.
    assign subtract         = (op == ALU_SUB) || (op == ALU_SLT);
    assign b_operand        = subtract ? ~b : b;
    assign {sum_carry, sum} = {1'b0, a} + {1'b0, b_operand} + (WIDTH+1)'(subtract);
    assign sum_overflow     = (a[WIDTH-1] == b_operand[WIDTH-1]) && (sum[WIDTH-1] != a[WIDTH-1]);
    assign shift            = b[$clog2(WIDTH)-1:0];

    always_comb begin
        case (op)
            ALU_ADD, ALU_SUB: result = sum;
            ALU_AND:          result = a & b;
            ALU_OR:           result = a | b;
            ALU_XOR:          result = a ^ b;
            ALU_SLL:          result = a << shift;
            ALU_SRL:          result = a >> shift;
            // a < b when the sign of a - b, corrected for overflow, is negative.
            ALU_SLT:          result = {{(WIDTH-1){1'b0}}, sum[WIDTH-1] ^ sum_overflow};
            default:          result = '0;
        endcase
    end

    assign zero     = (result == '0);
    assign carry    = (op == ALU_ADD || op == ALU_SUB) && sum_carry;
    assign overflow = (op == ALU_ADD || op == ALU_SUB) && sum_overflow;

endmodule
