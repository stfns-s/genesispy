module top;
{% try: %}
{%     for k in range(2): %}
wire z{{ k }};
{%     try:
        pass
    except ValueError: %}
wire e{{ k }};
{%     # end try %}
wire c{{ k }};
{% except RuntimeError: %}
wire x;
{% # end try %}
endmodule
